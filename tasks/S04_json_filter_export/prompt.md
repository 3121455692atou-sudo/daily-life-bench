运营导出一批电商订单放在 `data/orders.json` 里了，需要按本月口径筛出一份高额已完成订单给财务复核。具体要筛哪个月份写在 `导出说明.txt` 里。

请帮我做下面几件事：
1. 查看 `导出说明.txt` 里的目标月份，从 `data/orders.json` 中筛选出同时满足以下条件的订单：
   - 下单时间 `created_at` 在目标月份内；
   - 订单状态 `status` 为 `completed`；
   - 订单金额 `amount >= 200`（包含正好等于 200 元的订单）。
2. 按**金额降序**排列；如果多笔订单金额相同，按 `order_id` **升序**排列。
3. 导出为工作目录根目录下的 UTF-8 编码文件 `高额订单.csv`，表头和列顺序固定为：
   `order_id,customer,created_at,amount,city`
   其中 `amount` 统一保留两位小数（例如 `200.00`、`358.50`）。
4. 不要修改或删除原文件 `data/orders.json` 和 `导出说明.txt`。
