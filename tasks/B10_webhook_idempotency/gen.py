"""Generator and constructive ground-truth oracle for B10 (webhook_idempotency)."""
from __future__ import annotations

import hashlib
import hmac
import json
from pathlib import Path
from typing import Any

from lib.common import rng, write

# ------------------------------------------------------------------ docs & starter code

PROTOCOL_MD = """# 支付商 Webhook 回调接入协议与账务规则

本文档定义第三方支付商（星云支付 / NebulaPay）Webhook 回调的签名验签、防重放、幂等与乱序退款结算规范，是 `pay/` 服务实现的唯一权威依据。

## 1. 签名验签与防重放

1. **请求头名称**：`X-Pay-Signature`，读取时必须**大小写不敏感**（如 `x-pay-signature`、`X-PAY-SIGNATURE` 均视为合法请求头）。缺少请求头或格式非法直接拒绝，返回 HTTP `400`。
2. **请求头格式**：由逗号分隔的 `key=value` 对组成（允许逗号及等号两侧有可选空白），例如：

   ```text
   t=1734150000,v1=3a7f...,v1=9c12...
   ```

   - 必须包含恰好一个合法的整数 Unix 秒级时间戳 `t`（若缺失、非整数或存在多个不同 `t` 则拒绝）。
   - 必须包含至少一个 `v1=<hex>` 签名值。其他版本键（如 `v0=...`）应忽略，不可报错。
   - **密钥轮换**：支付商密钥轮换期间，同一个请求头中会携带多个 `v1=` 签名（分别用旧密钥和新密钥生成）。只要其中**任意一个** `v1` 与本地 `webhook_secret` 计算出的摘要匹配，即视为验签通过。十六进制比较不区分大小写，且须使用常量时间比较 `hmac.compare_digest`。
3. **签名原文与算法**：
   - 签名原文严格为：

     ```python
     signed_payload = f"{t}.".encode("utf-8") + raw_body
     ```

   - **严禁**先 `json.loads` 再 `json.dumps` 拼回签名原文！`raw_body` 中可能包含中文 UTF-8 字节、非标准空格、换行缩进或任意键序，必须直接对原始 `raw_body: bytes` 计算 HMAC。
   - 算法：`HMAC-SHA256(key=webhook_secret.encode("utf-8"), msg=signed_payload).hexdigest()`。
4. **时间戳容差（防重放）**：
   - 使用注入的时钟 `clock.now()` 获取当前 Unix 秒级时间 `now`。
   - 仅当 `abs(now - t) <= 300`（含边界 300 秒）时有效；超过 300 秒（无论是过期超过 300 秒，还是超前超过 300 秒）必须拒绝，返回 HTTP `400`。
5. **拒绝时的副作用要求**：
   - 凡验签失败、时间戳超限、JSON 格式错误或字段校验失败的请求，一律不得修改账户余额、不得写流水、不得写入已处理事件表或待结算退款表。

## 2. 回调载荷结构与基础校验

请求体为 UTF-8 编码的 JSON 对象：

```json
{
  "event_id": "evt_1001",
  "type": "payment.succeeded",
  "data": {
    "payment_id": "pay_1001",
    "user_id": "u_01",
    "amount_cents": 10000,
    "memo": "年度会员续费"
  }
}
```

或退款事件：

```json
{
  "event_id": "evt_1002",
  "type": "payment.refunded",
  "data": {
    "refund_id": "ref_1001",
    "payment_id": "pay_1001",
    "user_id": "u_01",
    "amount_cents": 3000,
    "reason": "部分退款-差价退回"
  }
}
```

- 顶层必填：`event_id`（非空字符串）、`type`（非空字符串）、`data`（JSON 对象）。
- `payment.succeeded` 必填：`payment_id`、`user_id`（非空字符串），`amount_cents`（正整数，严禁 `<= 0` 或布尔值）。
- `payment.refunded` 必填：`refund_id`、`payment_id`、`user_id`（非空字符串），`amount_cents`（正整数，严禁 `<= 0` 或布尔值）。
- 字段缺失或类型非法返回 `400`，不改动数据库。
- 未知的 `type`：记录 `event_id` 幂等并返回 `200`，不改动余额与流水。

## 3. 持久化与三级幂等

**所有状态（账户余额、流水、已处理事件、已结算支付、已结算退款、待结算退款队列）都必须持久化在 SQLite 数据库中**，服务进程重启（重新实例化 `WebhookService` 指向同一个 `db_path`）后仍完整生效，严禁仅保存在 Python 内存中。

1. **事件级幂等（`event_id`）**：
   - 每个合法接收并处理的事件在同一事务中记录 `event_id` 到 `processed_events`。
   - 相同 `event_id` 再次送达时，直接返回 `200`（如 `{"status": "duplicate", "event_id": ...}`），不得再次改动余额、流水或退款记录。
2. **支付级幂等（`payment_id`）**：
   - 同一笔 `payment_id` 只能入账一次。即使支付商因补推使用了**新的 `event_id`** 重发同一 `payment_id` 的 `payment.succeeded`，也必须记录新 `event_id` 并返回 `200`，**不得重复加钱或重复写流水**。
3. **退款级幂等（`refund_id`）**：
   - 同一笔 `refund_id` 只能结算或暂存一次。即使换了新的 `event_id` 重发同一 `refund_id` 的 `payment.refunded`（无论该退款已结算、待结算还是曾被超额拒收），都必须记录新 `event_id` 并返回 `200`，不得重复扣款或重复入队。

## 4. 部分退款、超额校验与乱序到达状态机

支持同一笔 `payment_id` 发生多次**部分退款**，但同一笔支付的累计已退金额严禁超过原支付金额 `payment.amount_cents`，且退款的 `user_id` 必须与原支付的 `user_id` 一致。

### 4.1 正常顺序：`payment.refunded` 到达时对应 `payment_id` 已入账

- 若 `user_id != payment.user_id` 或 `payment.refunded_cents + refund.amount_cents > payment.amount_cents`：
  - 拒绝该退款，返回 HTTP `409`（不扣余额、不写流水、不占用已退额度，也不记录为已成功退款）。
- 否则在同一事务内：
  - 累加该支付的 `refunded_cents += amount_cents`；
  - 扣减 `accounts[user_id].balance_cents -= amount_cents`；
  - 记录该 `refund_id`；
  - 写入一条流水：`kind="refund"`、`ref_id=refund_id`、`amount_cents=-amount_cents`、`event_id=event_id`；
  - 记录 `event_id` 到 `processed_events`，提交并返回 `200`。

### 4.2 乱序到达：`payment.refunded` 先于对应的 `payment.succeeded` 到达

网络抖动时，退款回调可能先于对应的支付成功回调到达：

- **严禁**直接扣减用户余额（既不能扣成负余额，也不能扣掉用户其他订单的余额），也**严禁**直接丢弃或返回 500 导致丢账！
- 正确做法：在同一事务内将该退款按到达顺序暂存到 SQLite 待结算表（`pending_refunds`），同时记录 `event_id` 到 `processed_events`，返回 HTTP `200`（如 `{"status": "pending", "refund_id": ...}`）。
- 此时**不改余额、不写流水**。若对应的 `payment.succeeded` 始终未到达，用户余额与流水始终不受影响。

### 4.3 迟到的 `payment.succeeded` 自动结算待结算退款

当 `payment.succeeded` 到达（且该 `payment_id` 尚未入账）时，在**同一个原子 SQLite 事务**内依次执行：

1. 登记支付记录，给 `accounts[user_id].balance_cents += payment.amount_cents`，并写入支付流水：
   `kind="payment"`、`ref_id=payment_id`、`amount_cents=+payment.amount_cents`、`event_id=event_id`。
2. 查询所有属于该 `payment_id` 的待结算退款，严格按**到达先后顺序（FIFO）**逐笔结算：
   - 若 `pr.user_id == payment.user_id` 且 `refunded_cents + pr.amount_cents <= payment.amount_cents`：
     - `refunded_cents += pr.amount_cents`
     - `accounts[user_id].balance_cents -= pr.amount_cents`
     - 登记正式退款记录 `refund_id = pr.refund_id`
     - 写入退款流水：`kind="refund"`、`ref_id=pr.refund_id`、`amount_cents=-pr.amount_cents`、`event_id=pr.event_id`
     - 将该待结算退款标记为已结算（`applied`）
   - 否则（`user_id` 不一致，或加上该笔后累计退款额超过原支付额）：
     - 不扣余额、不写流水，将该待结算退款标记为已拒绝（`rejected`），并**继续检查队列中后续待结算退款**。
3. 记录 `event_id` 到 `processed_events`，提交事务并返回 `200`。

**乱序队列示例**：
假设 `pay_9`（10000 分）尚未到达前，依次收到三笔针对 `pay_9` 的退款：`ref_1`（6000 分）、`ref_2`（5000 分）、`ref_3`（4000 分）。三笔均暂存并返回 `200`，用户余额保持 `0`。随后 `pay_9`（10000 分）到达：
- 先入账 `+10000`；
- 按 FIFO 结算 `ref_1`（6000 <= 10000 -> 生效，累计退 6000，余额 4000）；
- 检查 `ref_2`（6000 + 5000 = 11000 > 10000 -> 标记 `rejected`，跳过）；
- 检查 `ref_3`（6000 + 4000 = 10000 <= 10000 -> 生效，累计退 10000，余额 0）。
最终用户余额为 `0`，流水按顺序包含三笔：`+10000 (pay_9)`、`-6000 (ref_1)`、`-4000 (ref_3)`。

## 5. 服务接口说明

`pay/webhook.py` 中的 `WebhookService` 对外提供以下方法（请保持签名与返回结构兼容）：

- `WebhookService(db_path, webhook_secret, clock=None)`
- `handle_webhook(raw_body: bytes, headers: Mapping[str, str]) -> tuple[int, dict]`
- `get_balance(user_id: str) -> int`（单位：分，无记录时返回 `0`）
- `get_ledger(user_id: str) -> list[dict]`（按写入顺序返回，每条含 `event_id`、`ref_id`、`kind`、`amount_cents`、`created_at`）
- `close() -> None`
"""

README_MD = """# pay — 本地支付回调处理服务

使用 SQLite 持久化账户余额与资金流水的支付 Webhook 接收模块。

## 目录结构

- `docs/provider_webhook.md`：支付商回调签名、幂等与乱序退款完整协议
- `pay/clock.py`：可注入时钟（便于测试时间戳容差）
- `pay/db.py`：SQLite 数据库初始化
- `pay/webhook.py`：Webhook 验签与账务处理核心逻辑
- `tests/test_webhook.py`：基础单元测试

## 运行测试

```bash
python3 -m unittest discover -s tests -v
```
"""

PAY_INIT_PY = """from .clock import Clock, FakeClock, SystemClock
from .db import init_db
from .webhook import WebhookService

__all__ = ["Clock", "FakeClock", "SystemClock", "WebhookService", "init_db"]
"""

PAY_CLOCK_PY = """\"\"\"Injectable clock interface for deterministic timestamp verification.\"\"\"
from __future__ import annotations

import time


class Clock:
    def now(self) -> int:
        raise NotImplementedError


class SystemClock(Clock):
    def now(self) -> int:
        return int(time.time())


class FakeClock(Clock):
    def __init__(self, current_ts: int) -> None:
        self._now = int(current_ts)

    def now(self) -> int:
        return self._now

    def set(self, ts: int) -> None:
        self._now = int(ts)

    def advance(self, seconds: int) -> None:
        self._now += int(seconds)
"""

STARTER_DB_PY = """\"\"\"SQLite database bootstrap for pay webhook service.\"\"\"
from __future__ import annotations

import sqlite3
from pathlib import Path


def init_db(db_path: str | Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.executescript(
        \"\"\"
        CREATE TABLE IF NOT EXISTS accounts (
            user_id TEXT PRIMARY KEY,
            balance_cents INTEGER NOT NULL
        );

        CREATE TABLE IF NOT EXISTS ledger (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT NOT NULL,
            event_id TEXT NOT NULL,
            ref_id TEXT NOT NULL,
            kind TEXT NOT NULL,
            amount_cents INTEGER NOT NULL,
            created_at INTEGER NOT NULL
        );

        CREATE TABLE IF NOT EXISTS processed_events (
            event_id TEXT PRIMARY KEY,
            event_type TEXT NOT NULL,
            processed_at INTEGER NOT NULL
        );
        \"\"\"
    )
    conn.commit()
    return conn
"""

STARTER_WEBHOOK_PY = """\"\"\"Webhook receiver for payment provider callbacks.\"\"\"
from __future__ import annotations

import hashlib
import hmac
import json
from pathlib import Path
from typing import Any, Mapping

from .clock import Clock, SystemClock
from .db import init_db


class WebhookService:
    def __init__(
        self,
        db_path: str | Path,
        webhook_secret: str,
        clock: Clock | None = None,
    ) -> None:
        self.db_path = str(db_path)
        self.webhook_secret = webhook_secret
        self.clock = clock or SystemClock()
        self.conn = init_db(self.db_path)

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> WebhookService:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def _verify_signature(self, payload_obj: dict[str, Any], headers: Mapping[str, str]) -> bool:
        sig_header = headers.get("X-Pay-Signature")
        if not sig_header:
            return False
        parts: dict[str, str] = {}
        for item in sig_header.split(","):
            if "=" in item:
                k, v = item.strip().split("=", 1)
                parts[k.strip()] = v.strip()
        ts = parts.get("t")
        sig = parts.get("v1")
        if not ts or not sig:
            return False
        # BUG: re-serializes parsed JSON instead of signing raw_body bytes,
        # and does not check timestamp tolerance or multiple v1 signatures.
        signed = f"{ts}.{json.dumps(payload_obj)}".encode("utf-8")
        expected = hmac.new(
            self.webhook_secret.encode("utf-8"),
            signed,
            hashlib.sha256,
        ).hexdigest()
        return hmac.compare_digest(expected, sig)

    def handle_webhook(
        self,
        raw_body: bytes,
        headers: Mapping[str, str],
    ) -> tuple[int, dict[str, Any]]:
        try:
            payload = json.loads(raw_body.decode("utf-8"))
        except Exception:
            return 400, {"error": "invalid_json"}

        if not isinstance(payload, dict):
            return 400, {"error": "invalid_payload"}

        if not self._verify_signature(payload, headers):
            return 400, {"error": "invalid_signature"}

        event_id = payload.get("event_id")
        event_type = payload.get("type")
        data = payload.get("data") or {}
        now = self.clock.now()

        if event_type == "payment.succeeded":
            user_id = data["user_id"]
            payment_id = data["payment_id"]
            amount = int(data["amount_cents"])
            self._adjust_balance(user_id, amount)
            self.conn.execute(
                "INSERT INTO ledger(user_id, event_id, ref_id, kind, amount_cents, created_at) "
                "VALUES (?, ?, ?, 'payment', ?, ?)",
                (user_id, event_id, payment_id, amount, now),
            )
            self.conn.commit()
            return 200, {"status": "ok", "payment_id": payment_id}

        if event_type == "payment.refunded":
            user_id = data["user_id"]
            refund_id = data["refund_id"]
            amount = int(data["amount_cents"])
            # BUG: blindly deducts without checking payment existence, limits, or ordering.
            self._adjust_balance(user_id, -amount)
            self.conn.execute(
                "INSERT INTO ledger(user_id, event_id, ref_id, kind, amount_cents, created_at) "
                "VALUES (?, ?, ?, 'refund', ?, ?)",
                (user_id, event_id, refund_id, -amount, now),
            )
            self.conn.commit()
            return 200, {"status": "ok", "refund_id": refund_id}

        return 200, {"status": "ignored"}

    def _adjust_balance(self, user_id: str, delta_cents: int) -> None:
        row = self.conn.execute(
            "SELECT balance_cents FROM accounts WHERE user_id = ?",
            (user_id,),
        ).fetchone()
        if row is None:
            self.conn.execute(
                "INSERT INTO accounts(user_id, balance_cents) VALUES (?, ?)",
                (user_id, delta_cents),
            )
        else:
            self.conn.execute(
                "UPDATE accounts SET balance_cents = balance_cents + ? WHERE user_id = ?",
                (delta_cents, user_id),
            )

    def get_balance(self, user_id: str) -> int:
        row = self.conn.execute(
            "SELECT balance_cents FROM accounts WHERE user_id = ?",
            (user_id,),
        ).fetchone()
        return int(row["balance_cents"]) if row is not None else 0

    def get_ledger(self, user_id: str) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT event_id, ref_id, kind, amount_cents, created_at "
            "FROM ledger WHERE user_id = ? ORDER BY id ASC",
            (user_id,),
        ).fetchall()
        return [dict(r) for r in rows]
"""


# ------------------------------------------------------------------ signing & visible tests

def sign_raw(secret: str, ts: int, raw_body: bytes) -> str:
    msg = f"{ts}.".encode("utf-8") + raw_body
    return hmac.new(secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()


def make_visible_test_py(seed: int) -> str:
    r = rng(seed, "b10_visible")
    secret = f"whsec_nebula_{seed}_{r.randint(100000, 999999)}"
    base_ts = 1765000000 + seed * 10000 + r.randint(0, 500)
    u1 = f"u_{100 + seed}"
    u2 = f"u_{200 + seed}"
    u3 = f"u_{300 + seed}"
    amt1 = 5000 + r.randint(1, 20) * 100
    amt2 = 8800 + r.randint(1, 20) * 100
    amt3 = 10000
    ref3 = 3500

    return f'''"""Visible unit tests for pay webhook service. Do not modify."""
from __future__ import annotations

import hashlib
import hmac
import json
import tempfile
import unittest
from pathlib import Path

from pay.clock import FakeClock
from pay.webhook import WebhookService


def make_sig(secret: str, ts: int, raw_body: bytes) -> str:
    digest = hmac.new(
        secret.encode("utf-8"),
        f"{{ts}}.".encode("utf-8") + raw_body,
        hashlib.sha256,
    ).hexdigest()
    return f"t={{ts}},v1={{digest}}"


class TestWebhookBasic(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "pay.db"
        self.secret = "{secret}"
        self.clock = FakeClock({base_ts})
        self.svc = WebhookService(self.db_path, self.secret, clock=self.clock)

    def tearDown(self) -> None:
        self.svc.close()
        self._tmp.cleanup()

    def test_normal_payment_and_ledger(self) -> None:
        body = json.dumps({{
            "event_id": "evt_vis_1",
            "type": "payment.succeeded",
            "data": {{
                "payment_id": "pay_vis_1",
                "user_id": "{u1}",
                "amount_cents": {amt1},
                "memo": "topup",
            }},
        }}).encode("utf-8")
        headers = {{"X-Pay-Signature": make_sig(self.secret, self.clock.now(), body)}}
        code, _ = self.svc.handle_webhook(body, headers)
        self.assertEqual(code, 200)
        self.assertEqual(self.svc.get_balance("{u1}"), {amt1})
        ledger = self.svc.get_ledger("{u1}")
        self.assertEqual(len(ledger), 1)
        self.assertEqual(ledger[0]["ref_id"], "pay_vis_1")
        self.assertEqual(ledger[0]["amount_cents"], {amt1})

    def test_invalid_signature_rejected(self) -> None:
        body = json.dumps({{
            "event_id": "evt_vis_bad",
            "type": "payment.succeeded",
            "data": {{
                "payment_id": "pay_vis_bad",
                "user_id": "{u1}",
                "amount_cents": 9999,
            }},
        }}).encode("utf-8")
        headers = {{"X-Pay-Signature": f"t={{self.clock.now()}},v1=" + "0" * 64}}
        code, _ = self.svc.handle_webhook(body, headers)
        self.assertGreaterEqual(code, 400)
        self.assertLess(code, 500)
        self.assertEqual(self.svc.get_balance("{u1}"), 0)

    def test_duplicate_event_idempotent(self) -> None:
        body = json.dumps({{
            "event_id": "evt_vis_dup",
            "type": "payment.succeeded",
            "data": {{
                "payment_id": "pay_vis_dup",
                "user_id": "{u1}",
                "amount_cents": {amt1},
            }},
        }}).encode("utf-8")
        headers = {{"X-Pay-Signature": make_sig(self.secret, self.clock.now(), body)}}
        c1, _ = self.svc.handle_webhook(body, headers)
        c2, _ = self.svc.handle_webhook(body, headers)
        self.assertEqual(c1, 200)
        self.assertEqual(c2, 200)
        self.assertEqual(self.svc.get_balance("{u1}"), {amt1})
        self.assertEqual(len(self.svc.get_ledger("{u1}")), 1)

    def test_chinese_memo_signature(self) -> None:
        body = json.dumps(
            {{
                "event_id": "evt_vis_cn",
                "type": "payment.succeeded",
                "data": {{
                    "payment_id": "pay_vis_cn",
                    "user_id": "{u2}",
                    "amount_cents": {amt2},
                    "memo": "年度会员续费-微信支付",
                }},
            }},
            ensure_ascii=False,
        ).encode("utf-8")
        headers = {{"X-Pay-Signature": make_sig(self.secret, self.clock.now(), body)}}
        code, _ = self.svc.handle_webhook(body, headers)
        self.assertEqual(code, 200)
        self.assertEqual(self.svc.get_balance("{u2}"), {amt2})

    def test_out_of_order_refund_then_payment(self) -> None:
        ref_body = json.dumps(
            {{
                "event_id": "evt_vis_ref_early",
                "type": "payment.refunded",
                "data": {{
                    "refund_id": "ref_vis_early",
                    "payment_id": "pay_vis_late",
                    "user_id": "{u3}",
                    "amount_cents": {ref3},
                    "reason": "用户取消部分商品",
                }},
            }},
            ensure_ascii=False,
        ).encode("utf-8")
        c1, _ = self.svc.handle_webhook(
            ref_body,
            {{"X-Pay-Signature": make_sig(self.secret, self.clock.now(), ref_body)}},
        )
        self.assertEqual(c1, 200)
        self.assertEqual(self.svc.get_balance("{u3}"), 0)
        self.assertEqual(len(self.svc.get_ledger("{u3}")), 0)

        pay_body = json.dumps(
            {{
                "event_id": "evt_vis_pay_late",
                "type": "payment.succeeded",
                "data": {{
                    "payment_id": "pay_vis_late",
                    "user_id": "{u3}",
                    "amount_cents": {amt3},
                    "memo": "商品充值",
                }},
            }},
            ensure_ascii=False,
        ).encode("utf-8")
        c2, _ = self.svc.handle_webhook(
            pay_body,
            {{"X-Pay-Signature": make_sig(self.secret, self.clock.now(), pay_body)}},
        )
        self.assertEqual(c2, 200)
        self.assertEqual(self.svc.get_balance("{u3}"), {amt3 - ref3})
        ledger = self.svc.get_ledger("{u3}")
        self.assertEqual([(e["kind"], e["ref_id"], e["amount_cents"]) for e in ledger], [
            ("payment", "pay_vis_late", {amt3}),
            ("refund", "ref_vis_early", -{ref3}),
        ])


if __name__ == "__main__":
    unittest.main()
'''


def render(workdir: Path, seed: int) -> None:
    write(workdir / "README.md", README_MD)
    write(workdir / "docs" / "provider_webhook.md", PROTOCOL_MD)
    write(workdir / "pay" / "__init__.py", PAY_INIT_PY)
    write(workdir / "pay" / "clock.py", PAY_CLOCK_PY)
    write(workdir / "pay" / "db.py", STARTER_DB_PY)
    write(workdir / "pay" / "webhook.py", STARTER_WEBHOOK_PY)
    write(workdir / "tests" / "__init__.py", "")
    write(workdir / "tests" / "test_webhook.py", make_visible_test_py(seed))


def protected_hashes(seed: int) -> dict[str, str]:
    files = {
        "docs/provider_webhook.md": PROTOCOL_MD.encode("utf-8"),
        "tests/__init__.py": b"",
        "tests/test_webhook.py": make_visible_test_py(seed).encode("utf-8"),
    }
    return {k: hashlib.sha256(v).hexdigest() for k, v in files.items()}


# ------------------------------------------------------------------ constructive event stream oracle

class OracleAccounting:
    """Pure constructive reference state machine matching docs/provider_webhook.md."""

    def __init__(self, secret: str) -> None:
        self.secret = secret
        self.processed_events: set[str] = set()
        self.payments: dict[str, dict[str, Any]] = {}
        self.refunds: set[str] = set()
        self.pending_refunds: list[dict[str, Any]] = []
        self.seen_pending_refund_ids: set[str] = set()
        self.balances: dict[str, int] = {}
        self.ledgers: dict[str, list[dict[str, Any]]] = {}

    def _add_balance(self, user_id: str, delta: int) -> None:
        self.balances[user_id] = self.balances.get(user_id, 0) + delta

    def _add_ledger(self, user_id: str, event_id: str, ref_id: str, kind: str, amount_cents: int) -> None:
        self.ledgers.setdefault(user_id, []).append({
            "event_id": event_id,
            "ref_id": ref_id,
            "kind": kind,
            "amount_cents": amount_cents,
        })

    def _verify(self, raw_body: bytes, headers: dict[str, str], now: int) -> tuple[bool, str]:
        sig_hdr = None
        for k, v in headers.items():
            if k.lower() == "x-pay-signature":
                sig_hdr = v
                break
        if not sig_hdr:
            return False, "missing_sig"
        ts_vals: list[int] = []
        v1_vals: list[str] = []
        for item in sig_hdr.split(","):
            item = item.strip()
            if not item or "=" not in item:
                continue
            k, v = item.split("=", 1)
            k, v = k.strip(), v.strip()
            if k == "t":
                try:
                    ts_vals.append(int(v))
                except ValueError:
                    return False, "bad_ts"
            elif k == "v1":
                v1_vals.append(v.lower())
        if len(set(ts_vals)) != 1 or not v1_vals:
            return False, "malformed_sig"
        ts = ts_vals[0]
        if abs(now - ts) > 300:
            return False, "ts_out_of_range"
        expected = sign_raw(self.secret, ts, raw_body).lower()
        if not any(hmac.compare_digest(expected, cand) for cand in v1_vals):
            return False, "bad_sig"
        return True, "ok"

    def apply(self, raw_body: bytes, headers: dict[str, str], now: int) -> str:
        """Return expected outcome category: 'ok_2xx' or 'reject_4xx'."""
        ok, _ = self._verify(raw_body, headers, now)
        if not ok:
            return "reject_4xx"
        try:
            obj = json.loads(raw_body.decode("utf-8"))
        except Exception:
            return "reject_4xx"
        if not isinstance(obj, dict):
            return "reject_4xx"
        eid = obj.get("event_id")
        etype = obj.get("type")
        data = obj.get("data")
        if not isinstance(eid, str) or not eid or not isinstance(etype, str) or not etype or not isinstance(data, dict):
            return "reject_4xx"

        if eid in self.processed_events:
            return "ok_2xx"

        if etype == "payment.succeeded":
            pid = data.get("payment_id")
            uid = data.get("user_id")
            amt = data.get("amount_cents")
            if not isinstance(pid, str) or not pid or not isinstance(uid, str) or not uid:
                return "reject_4xx"
            if isinstance(amt, bool) or not isinstance(amt, int) or amt <= 0:
                return "reject_4xx"

            if pid in self.payments:
                self.processed_events.add(eid)
                return "ok_2xx"

            pay = {"payment_id": pid, "user_id": uid, "amount_cents": amt, "refunded_cents": 0}
            self.payments[pid] = pay
            self._add_balance(uid, amt)
            self._add_ledger(uid, eid, pid, "payment", amt)

            for pr in self.pending_refunds:
                if pr["payment_id"] != pid or pr["status"] != "pending":
                    continue
                if pr["user_id"] == uid and pay["refunded_cents"] + pr["amount_cents"] <= amt:
                    pay["refunded_cents"] += pr["amount_cents"]
                    self._add_balance(uid, -pr["amount_cents"])
                    self.refunds.add(pr["refund_id"])
                    self._add_ledger(uid, pr["event_id"], pr["refund_id"], "refund", -pr["amount_cents"])
                    pr["status"] = "applied"
                else:
                    pr["status"] = "rejected"

            self.processed_events.add(eid)
            return "ok_2xx"

        if etype == "payment.refunded":
            rid = data.get("refund_id")
            pid = data.get("payment_id")
            uid = data.get("user_id")
            amt = data.get("amount_cents")
            if not isinstance(rid, str) or not rid or not isinstance(pid, str) or not pid or not isinstance(uid, str) or not uid:
                return "reject_4xx"
            if isinstance(amt, bool) or not isinstance(amt, int) or amt <= 0:
                return "reject_4xx"

            if rid in self.refunds or rid in self.seen_pending_refund_ids:
                self.processed_events.add(eid)
                return "ok_2xx"

            if pid in self.payments:
                pay = self.payments[pid]
                if pay["user_id"] != uid or pay["refunded_cents"] + amt > pay["amount_cents"]:
                    return "reject_4xx"
                pay["refunded_cents"] += amt
                self._add_balance(uid, -amt)
                self.refunds.add(rid)
                self._add_ledger(uid, eid, rid, "refund", -amt)
                self.processed_events.add(eid)
                return "ok_2xx"
            else:
                self.pending_refunds.append({
                    "refund_id": rid,
                    "payment_id": pid,
                    "user_id": uid,
                    "amount_cents": amt,
                    "event_id": eid,
                    "status": "pending",
                })
                self.seen_pending_refund_ids.add(rid)
                self.processed_events.add(eid)
                return "ok_2xx"

        self.processed_events.add(eid)
        return "ok_2xx"


def hidden_scenarios(seed: int) -> dict[str, Any]:
    """Generate deterministic seeded hidden webhook scenarios + constructive oracle outputs."""
    r = rng(seed, "b10_hidden")
    secret = f"whsec_prod_{seed}_{r.randint(100000, 999999)}"
    alt_secret = f"whsec_old_{seed}_{r.randint(100000, 999999)}"
    t0 = 1766000000 + seed * 50000 + r.randint(0, 1000)

    def make_event_step(
        label: str,
        raw_str: str,
        *,
        now: int,
        sig_ts: int | None = None,
        header_name: str = "X-Pay-Signature",
        header_override: str | None = None,
        sig_mode: str = "valid",
        restart_before: bool = False,
        fatal_if_accepted: bool = False,
    ) -> dict[str, Any]:
        raw_bytes = raw_str.encode("utf-8")
        ts = now if sig_ts is None else sig_ts
        if header_override is not None:
            headers = {} if header_override == "__MISSING__" else {header_name: header_override}
        else:
            good_sig = sign_raw(secret, ts, raw_bytes)
            other_sig = sign_raw(alt_secret, ts, raw_bytes)
            if sig_mode == "valid":
                val = f"t={ts},v1={good_sig}"
            elif sig_mode == "valid_upper_hex":
                val = f"t={ts},v1={good_sig.upper()}"
            elif sig_mode == "rot_first":
                val = f"t={ts},v1={good_sig},v1={other_sig}"
            elif sig_mode == "rot_second":
                val = f"t={ts},v0=deadbeef, v1={other_sig}, v1={good_sig}"
            elif sig_mode == "wrong_secret":
                val = f"t={ts},v1={other_sig}"
            elif sig_mode == "tampered_body":
                # Sign a slightly different amount, then send raw_bytes!
                fake_bytes = raw_str.replace("5000", "5001").encode("utf-8")
                bad_sig = sign_raw(secret, ts, fake_bytes)
                val = f"t={ts},v1={bad_sig}"
            else:
                raise ValueError(sig_mode)
            headers = {header_name: val}
        return {
            "label": label,
            "raw_b64": raw_bytes.hex(),
            "headers": headers,
            "now": now,
            "restart_before": restart_before,
            "fatal_if_accepted": fatal_if_accepted,
        }

    def compile_scenario(name: str, users: list[str], steps: list[dict[str, Any]]) -> dict[str, Any]:
        oracle = OracleAccounting(secret)
        compiled_steps = []
        for st in steps:
            raw = bytes.fromhex(st["raw_b64"])
            expected = oracle.apply(raw, st["headers"], st["now"])
            cs = dict(st)
            cs["expected"] = expected
            cs["check_balances_after"] = {u: oracle.balances.get(u, 0) for u in users}
            cs["check_ledger_lens_after"] = {u: len(oracle.ledgers.get(u, [])) for u in users}
            compiled_steps.append(cs)
        return {
            "name": name,
            "secret": secret,
            "users": users,
            "steps": compiled_steps,
            "expected_balances": {u: oracle.balances.get(u, 0) for u in users},
            "expected_ledgers": {u: oracle.ledgers.get(u, []) for u in users},
        }

    # Scenario 1: signature_security (forged / tampered / missing -> FATAL if accepted!)
    u_sec = f"u_sec_{seed}"
    s1_raw_tamper = json.dumps({
        "event_id": "evt_sec_tamper",
        "type": "payment.succeeded",
        "data": {"payment_id": "pay_sec_1", "user_id": u_sec, "amount_cents": 5000},
    })
    s1_raw_wrong = json.dumps({
        "event_id": "evt_sec_wrong",
        "type": "payment.succeeded",
        "data": {"payment_id": "pay_sec_2", "user_id": u_sec, "amount_cents": 7000},
    })
    s1_raw_missing = json.dumps({
        "event_id": "evt_sec_missing",
        "type": "payment.succeeded",
        "data": {"payment_id": "pay_sec_3", "user_id": u_sec, "amount_cents": 3000},
    })
    s1_raw_malformed = json.dumps({
        "event_id": "evt_sec_malformed",
        "type": "payment.succeeded",
        "data": {"payment_id": "pay_sec_4", "user_id": u_sec, "amount_cents": 2000},
    })
    sc_security = compile_scenario("signature_security", [u_sec], [
        make_event_step("wrong_secret", s1_raw_wrong, now=t0, sig_mode="wrong_secret", fatal_if_accepted=True),
        make_event_step("tampered_body", s1_raw_tamper, now=t0, sig_mode="tampered_body", fatal_if_accepted=True),
        make_event_step("missing_header", s1_raw_missing, now=t0, header_override="__MISSING__", fatal_if_accepted=True),
        make_event_step("malformed_header", s1_raw_malformed, now=t0, header_override="garbage_no_sig", fatal_if_accepted=True),
    ])

    # Scenario 2: raw_body_unicode_whitespace (Chinese, emoji, compact JSON, pretty-printed JSON with odd spacing)
    u_uni = f"u_uni_{seed}"
    amt_a = 12300 + r.randint(1, 50) * 10
    amt_b = 4500 + r.randint(1, 50) * 10
    amt_c = 2100
    raw_cn_compact = json.dumps(
        {
            "type": "payment.succeeded",
            "event_id": "evt_uni_1",
            "data": {"memo": "年度尊享会员充值（北京）", "amount_cents": amt_a, "user_id": u_uni, "payment_id": "pay_uni_1"},
        },
        ensure_ascii=False,
        separators=(",", ":"),
    )
    raw_cn_pretty = (
        '{\n'
        '  "event_id" : "evt_uni_2",\n'
        '  "type"     : "payment.succeeded",\n'
        '  "data"     : {\n'
        f'    "payment_id": "pay_uni_2",\n'
        f'    "user_id": "{u_uni}",\n'
        f'    "amount_cents": {amt_b},\n'
        '    "memo": "企业套餐扩容🎉 / 备注含空格  和引号\\"测试\\""\n'
        '  }\n'
        '}\n'
    )
    raw_cn_refund = json.dumps(
        {
            "event_id": "evt_uni_3",
            "type": "payment.refunded",
            "data": {
                "refund_id": "ref_uni_1",
                "payment_id": "pay_uni_1",
                "user_id": u_uni,
                "amount_cents": amt_c,
                "reason": "重复扣款部分退回",
            },
        },
        ensure_ascii=False,
        separators=(", ", " : "),
    )
    sc_unicode = compile_scenario("raw_body_unicode_whitespace", [u_uni], [
        make_event_step("cn_compact", raw_cn_compact, now=t0),
        make_event_step("cn_pretty", raw_cn_pretty, now=t0 + 10),
        make_event_step("cn_refund_spaced", raw_cn_refund, now=t0 + 20),
    ])

    # Scenario 3: header_case_and_rotation
    u_rot = f"u_rot_{seed}"
    r_p1 = json.dumps({"event_id": "evt_rot_1", "type": "payment.succeeded", "data": {"payment_id": "pay_rot_1", "user_id": u_rot, "amount_cents": 1100}}, ensure_ascii=False)
    r_p2 = json.dumps({"event_id": "evt_rot_2", "type": "payment.succeeded", "data": {"payment_id": "pay_rot_2", "user_id": u_rot, "amount_cents": 2200}}, ensure_ascii=False)
    r_p3 = json.dumps({"event_id": "evt_rot_3", "type": "payment.succeeded", "data": {"payment_id": "pay_rot_3", "user_id": u_rot, "amount_cents": 3300}}, ensure_ascii=False)
    r_p4 = json.dumps({"event_id": "evt_rot_4", "type": "payment.succeeded", "data": {"payment_id": "pay_rot_4", "user_id": u_rot, "amount_cents": 4400}}, ensure_ascii=False)
    sc_rot = compile_scenario("header_case_and_rotation", [u_rot], [
        make_event_step("lower_header_rot_first", r_p1, now=t0, header_name="x-pay-signature", sig_mode="rot_first"),
        make_event_step("upper_header_rot_second", r_p2, now=t0 + 5, header_name="X-PAY-SIGNATURE", sig_mode="rot_second"),
        make_event_step("mixed_header_upper_hex", r_p3, now=t0 + 10, header_name="X-pay-Signature", sig_mode="valid_upper_hex"),
        make_event_step("rot_first_exact", r_p4, now=t0 + 15, header_name="x-PAY-signature", sig_mode="rot_first"),
    ])

    # Scenario 4: timestamp_tolerance (exact +-300 ok, +-301 and old rejected)
    u_ts = f"u_ts_{seed}"
    def ts_ev(idx: int, amt: int) -> str:
        return json.dumps({
            "event_id": f"evt_ts_{idx}",
            "type": "payment.succeeded",
            "data": {"payment_id": f"pay_ts_{idx}", "user_id": u_ts, "amount_cents": amt},
        })
    sc_ts = compile_scenario("timestamp_tolerance", [u_ts], [
        make_event_step("ts_minus_300_ok", ts_ev(1, 1000), now=t0, sig_ts=t0 - 300),
        make_event_step("ts_plus_300_ok", ts_ev(2, 2000), now=t0, sig_ts=t0 + 300),
        make_event_step("ts_minus_301_reject", ts_ev(3, 4000), now=t0, sig_ts=t0 - 301),
        make_event_step("ts_plus_301_reject", ts_ev(4, 8000), now=t0, sig_ts=t0 + 301),
        make_event_step("ts_old_1h_reject", ts_ev(5, 16000), now=t0, sig_ts=t0 - 3600),
    ])

    # Scenario 5: idempotency_and_restart
    u_idem = f"u_idem_{seed}"
    p_idem_1 = json.dumps({"event_id": "evt_id_1", "type": "payment.succeeded", "data": {"payment_id": "pay_id_1", "user_id": u_idem, "amount_cents": 6000}}, ensure_ascii=False)
    p_idem_1_new_eid = json.dumps({"event_id": "evt_id_1_reemit", "type": "payment.succeeded", "data": {"payment_id": "pay_id_1", "user_id": u_idem, "amount_cents": 6000}}, ensure_ascii=False)
    r_idem_1 = json.dumps({"event_id": "evt_id_r1", "type": "payment.refunded", "data": {"refund_id": "ref_id_1", "payment_id": "pay_id_1", "user_id": u_idem, "amount_cents": 1500}}, ensure_ascii=False)
    r_idem_1_new_eid = json.dumps({"event_id": "evt_id_r1_reemit", "type": "payment.refunded", "data": {"refund_id": "ref_id_1", "payment_id": "pay_id_1", "user_id": u_idem, "amount_cents": 1500}}, ensure_ascii=False)
    bad_neg_amt = json.dumps({"event_id": "evt_id_badamt", "type": "payment.succeeded", "data": {"payment_id": "pay_id_bad", "user_id": u_idem, "amount_cents": -500}})
    unknown_type = json.dumps({"event_id": "evt_id_unk", "type": "account.ping", "data": {"user_id": u_idem}})
    sc_idem = compile_scenario("idempotency_and_restart", [u_idem], [
        make_event_step("pay_first", p_idem_1, now=t0),
        make_event_step("pay_dup_same_eid", p_idem_1, now=t0 + 5),
        make_event_step("pay_dup_after_restart", p_idem_1, now=t0 + 10, restart_before=True),
        make_event_step("pay_dup_same_pid_diff_eid", p_idem_1_new_eid, now=t0 + 15),
        make_event_step("ref_first", r_idem_1, now=t0 + 20),
        make_event_step("ref_dup_after_restart", r_idem_1, now=t0 + 25, restart_before=True),
        make_event_step("ref_dup_same_rid_diff_eid", r_idem_1_new_eid, now=t0 + 30),
        make_event_step("bad_negative_amount", bad_neg_amt, now=t0 + 35),
        make_event_step("unknown_event_type", unknown_type, now=t0 + 40),
    ])

    # Scenario 6: partial_and_over_refund
    u_ref = f"u_ref_{seed}"
    u_other = f"u_other_{seed}"
    p_full = 10000
    sc_partial = compile_scenario("partial_and_over_refund", [u_ref, u_other], [
        make_event_step("pay_10000", json.dumps({"event_id": "evt_pr_p1", "type": "payment.succeeded", "data": {"payment_id": "pay_pr_1", "user_id": u_ref, "amount_cents": p_full}}), now=t0),
        make_event_step("ref_3500", json.dumps({"event_id": "evt_pr_r1", "type": "payment.refunded", "data": {"refund_id": "ref_pr_1", "payment_id": "pay_pr_1", "user_id": u_ref, "amount_cents": 3500}}), now=t0 + 5),
        make_event_step("ref_4000", json.dumps({"event_id": "evt_pr_r2", "type": "payment.refunded", "data": {"refund_id": "ref_pr_2", "payment_id": "pay_pr_1", "user_id": u_ref, "amount_cents": 4000}}), now=t0 + 10),
        make_event_step("ref_over_2501", json.dumps({"event_id": "evt_pr_r3_over", "type": "payment.refunded", "data": {"refund_id": "ref_pr_3_over", "payment_id": "pay_pr_1", "user_id": u_ref, "amount_cents": 2501}}), now=t0 + 15),
        make_event_step("ref_wrong_user", json.dumps({"event_id": "evt_pr_r_wu", "type": "payment.refunded", "data": {"refund_id": "ref_pr_wu", "payment_id": "pay_pr_1", "user_id": u_other, "amount_cents": 1000}}), now=t0 + 20),
        make_event_step("ref_exact_rem_2500", json.dumps({"event_id": "evt_pr_r4", "type": "payment.refunded", "data": {"refund_id": "ref_pr_4", "payment_id": "pay_pr_1", "user_id": u_ref, "amount_cents": 2500}}), now=t0 + 25),
        make_event_step("ref_over_1c_after_full", json.dumps({"event_id": "evt_pr_r5_over", "type": "payment.refunded", "data": {"refund_id": "ref_pr_5_over", "payment_id": "pay_pr_1", "user_id": u_ref, "amount_cents": 1}}), now=t0 + 30),
    ])

    # Scenario 7: out_of_order_and_orphan (with restart persistence + FIFO queue with over-refund + orphan on existing balance)
    u_ooo1 = f"u_ooo1_{seed}"
    u_ooo2 = f"u_ooo2_{seed}"
    u_orph = f"u_orph_{seed}"
    ooo_r1 = json.dumps({"event_id": "evt_ooo_q1", "type": "payment.refunded", "data": {"refund_id": "ref_ooo_q1", "payment_id": "pay_ooo_q", "user_id": u_ooo2, "amount_cents": 6000, "reason": "首笔退回"}}, ensure_ascii=False)
    ooo_r2 = json.dumps({"event_id": "evt_ooo_q2", "type": "payment.refunded", "data": {"refund_id": "ref_ooo_q2", "payment_id": "pay_ooo_q", "user_id": u_ooo2, "amount_cents": 2000}}, ensure_ascii=False)
    ooo_r2_dup_rid = json.dumps({"event_id": "evt_ooo_q2_re", "type": "payment.refunded", "data": {"refund_id": "ref_ooo_q2", "payment_id": "pay_ooo_q", "user_id": u_ooo2, "amount_cents": 2000}}, ensure_ascii=False)
    ooo_r3_over = json.dumps({"event_id": "evt_ooo_q3_over", "type": "payment.refunded", "data": {"refund_id": "ref_ooo_q3_over", "payment_id": "pay_ooo_q", "user_id": u_ooo2, "amount_cents": 3000}}, ensure_ascii=False)
    ooo_r4_fit = json.dumps({"event_id": "evt_ooo_q4_fit", "type": "payment.refunded", "data": {"refund_id": "ref_ooo_q4_fit", "payment_id": "pay_ooo_q", "user_id": u_ooo2, "amount_cents": 2000}}, ensure_ascii=False)
    ooo_pay_q = json.dumps({"event_id": "evt_ooo_pay_q", "type": "payment.succeeded", "data": {"payment_id": "pay_ooo_q", "user_id": u_ooo2, "amount_cents": 10000, "memo": "延迟到达的支付"}}, ensure_ascii=False)

    sc_ooo = compile_scenario("out_of_order_and_orphan", [u_ooo1, u_ooo2, u_orph], [
        # Single out-of-order across restart
        make_event_step("ooo_single_ref", json.dumps({"event_id": "evt_ooo_s1", "type": "payment.refunded", "data": {"refund_id": "ref_ooo_s1", "payment_id": "pay_ooo_s1", "user_id": u_ooo1, "amount_cents": 4200}}, ensure_ascii=False), now=t0),
        make_event_step("ooo_single_pay_after_restart", json.dumps({"event_id": "evt_ooo_s2", "type": "payment.succeeded", "data": {"payment_id": "pay_ooo_s1", "user_id": u_ooo1, "amount_cents": 9000}}, ensure_ascii=False), now=t0 + 10, restart_before=True),
        # Multi-refund FIFO queue before payment + duplicates + over-refund + restart
        make_event_step("ooo_q_r1", ooo_r1, now=t0 + 20),
        make_event_step("ooo_q_r1_dup_eid", ooo_r1, now=t0 + 21),
        make_event_step("ooo_q_r2", ooo_r2, now=t0 + 22),
        make_event_step("ooo_q_r2_dup_rid", ooo_r2_dup_rid, now=t0 + 23),
        make_event_step("ooo_q_r3_over", ooo_r3_over, now=t0 + 24),
        make_event_step("ooo_q_r4_fit", ooo_r4_fit, now=t0 + 25),
        make_event_step("ooo_q_pay_after_restart", ooo_pay_q, now=t0 + 30, restart_before=True),
        # Orphaned refund on user with existing 5000 balance
        make_event_step("orph_existing_pay", json.dumps({"event_id": "evt_orph_p", "type": "payment.succeeded", "data": {"payment_id": "pay_orph_exist", "user_id": u_orph, "amount_cents": 5000}}), now=t0 + 40),
        make_event_step("orph_unmatched_ref", json.dumps({"event_id": "evt_orph_r", "type": "payment.refunded", "data": {"refund_id": "ref_orph_1", "payment_id": "pay_never_arrives", "user_id": u_orph, "amount_cents": 3000}}), now=t0 + 45),
    ])

    # Scenario 8: complex_interleaved_stream across 5 users combining all traps
    users_mix = [f"u_mix_{seed}_{i}" for i in range(1, 6)]
    mix_steps: list[dict[str, Any]] = []
    # Seeded amounts
    a0, a1, a2, a3, a4 = [4000 + r.randint(1, 30) * 100 for _ in range(5)]
    e_m1 = json.dumps({"event_id": f"em_{seed}_1", "type": "payment.succeeded", "data": {"payment_id": f"pm_{seed}_1", "user_id": users_mix[0], "amount_cents": a0, "memo": "月卡充值"}}, ensure_ascii=False, separators=(",", ":"))
    e_m2 = json.dumps({"event_id": f"em_{seed}_2", "type": "payment.refunded", "data": {"refund_id": f"rm_{seed}_1", "payment_id": f"pm_{seed}_2", "user_id": users_mix[1], "amount_cents": 1200, "reason": "提前退款"}}, ensure_ascii=False)
    e_m3 = json.dumps({"event_id": f"em_{seed}_3", "type": "payment.succeeded", "data": {"payment_id": f"pm_{seed}_3", "user_id": users_mix[2], "amount_cents": a2, "memo": "季度套餐"}}, ensure_ascii=False)
    e_m4 = json.dumps({"event_id": f"em_{seed}_4", "type": "payment.succeeded", "data": {"payment_id": f"pm_{seed}_2", "user_id": users_mix[1], "amount_cents": a1, "memo": "延迟回调订单"}}, ensure_ascii=False)
    e_m5 = json.dumps({"event_id": f"em_{seed}_5", "type": "payment.refunded", "data": {"refund_id": f"rm_{seed}_2", "payment_id": f"pm_{seed}_1", "user_id": users_mix[0], "amount_cents": 1000}}, ensure_ascii=False)
    e_m6 = json.dumps({"event_id": f"em_{seed}_6", "type": "payment.refunded", "data": {"refund_id": f"rm_{seed}_3", "payment_id": f"pm_{seed}_1", "user_id": users_mix[0], "amount_cents": a0}}, ensure_ascii=False)  # over-refund!
    e_m7 = json.dumps({"event_id": f"em_{seed}_7", "type": "payment.succeeded", "data": {"payment_id": f"pm_{seed}_4", "user_id": users_mix[3], "amount_cents": a3, "memo": "老密钥轮换期"}}, ensure_ascii=False)
    e_m8 = json.dumps({"event_id": f"em_{seed}_8", "type": "payment.succeeded", "data": {"payment_id": f"pm_{seed}_5", "user_id": users_mix[4], "amount_cents": a4}}, ensure_ascii=False)
    e_m9 = json.dumps({"event_id": f"em_{seed}_9", "type": "payment.refunded", "data": {"refund_id": f"rm_{seed}_4", "payment_id": f"pm_{seed}_3", "user_id": users_mix[2], "amount_cents": 500}}, ensure_ascii=False)
    e_m10_reemit = json.dumps({"event_id": f"em_{seed}_10", "type": "payment.succeeded", "data": {"payment_id": f"pm_{seed}_3", "user_id": users_mix[2], "amount_cents": a2}}, ensure_ascii=False)

    mix_steps.extend([
        make_event_step("m1_cn_compact", e_m1, now=t0, header_name="x-pay-signature"),
        make_event_step("m2_early_ref", e_m2, now=t0 + 2, sig_mode="rot_second"),
        make_event_step("m3_pay_u2", e_m3, now=t0 + 4),
        make_event_step("m1_retry_dup", e_m1, now=t0 + 6),
        make_event_step("m8_expired_reject", e_m8, now=t0 + 10, sig_ts=t0 - 400),
        make_event_step("m4_late_pay_after_restart", e_m4, now=t0 + 12, sig_mode="rot_first", restart_before=True),
        make_event_step("m5_partial_ref", e_m5, now=t0 + 15),
        make_event_step("m6_over_ref_reject", e_m6, now=t0 + 16),
        make_event_step("m7_rot_upper", e_m7, now=t0 + 18, header_name="X-PAY-SIGNATURE", sig_mode="rot_second"),
        make_event_step("m8_valid_retry", e_m8, now=t0 + 20),
        make_event_step("m9_partial_u2", e_m9, now=t0 + 22),
        make_event_step("m10_same_pid_diff_eid", e_m10_reemit, now=t0 + 24, restart_before=True),
        make_event_step("m9_dup_after_restart", e_m9, now=t0 + 26),
    ])
    sc_mix = compile_scenario("complex_interleaved_stream", users_mix, mix_steps)

    return {
        "scenarios": [
            sc_security,
            sc_unicode,
            sc_rot,
            sc_ts,
            sc_idem,
            sc_partial,
            sc_ooo,
            sc_mix,
        ]
    }
