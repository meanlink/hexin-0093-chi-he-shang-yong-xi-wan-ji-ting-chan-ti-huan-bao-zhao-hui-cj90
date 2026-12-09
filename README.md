# 齿盒

齿盒为商业厨房设备售后站查找停产洗碗机的可装替换包。工程员提交旧零件号、铭牌后的实测接口、现场症状和计划换件时间，库管得到可留货的实体包序列号。供货商公告和扫码记录含错行时，服务保留能用的记录并列出被隔离的行。

## 使用场景

北码头售后站的 12 名技术员服务四个校园食堂。报修台先在纸本替换手册找旧 SKU，再问供应商，最后发消息确认仓位。报码重名、四舍五入后的孔径和晚到的批检通知会造成错发。齿盒接收接口量规、厂商替代公告、质检和收货记录，把匹配证据和实体序列留给库管与安装人员。

- `viewer` 可以查找兼容包，查看物料定义，使用 `viewer-demo` 登录。
- `operator` 可以登记实测、扫码入库、留货、撤留和签收，使用 `operator-demo` 登录。
- `admin` 可提交挂牌参数、供方公告、资质和召回，使用 `admin-demo` 登录。

## 启动与演示

Python 3.11.2 直接运行，无需安装包。

```sh
python3 -m app seed
python3 -m app demo
python3 -m app commands --role operator
python3 -m app call machine-card --role operator --body '{"serial":"DW-BLUE-17"}'
python3 -m app call recommend-pack --body '{"shortlist":"FIND-CLI","serial":"DW-BLUE-17","depot":"NORTH","symptom":"circulation pressure leak","old_sku":"DISCO-033","fit_time":1802760000}'
python3 -m unittest -v
```

`demo` 在临时库里连贯执行报修、脏行整理、检索、留货、停发、撤留和重算，打印一份 JSON。参见 [报修剧本](docs/shift-replay.md)。直接启动 API 使用 `python3 -m app api`，默认监听 8000。运行 `docker compose up --build --wait` 可同时启动 API、HTTP 网关、数据库镜像、后台巡检和审计检查。默认端口见 `.env.example`。

登录使用 `POST /session`，命令通过 `POST /commands/<命令名>` 提交 JSON 请求体，并带授权令牌。查看 [HTTP 接口](docs/http.md) 和 [角色权限](docs/roles.md)。开发账号和签名密钥用于本地环境。

## 业务数据

SQLite WAL 存机器和实测版本、公告入库报表、质检决定、收货序列号、检索证据和领料签单。量规、机型和产品电气约束必须全部匹配。名称、现场用语和厂商替换号各自排序后用加权倒数名次融合，排序证据只供选件，出库以当前资质、机器实测和批次状态为准。召回影响清单区分仍在库内的留货与已交付替换包，售后可记录停用通知、现场隔离和升级单。

`domain/` 按量规、物料、品控、库房、拣货组织，持久化约束由 `domain/schema.sql` 与迁移维护。`runtime/` 负责交易、权限、网关和运行维护。`tests/` 包含业务和并发留货测试。许可证见 [LICENSE](LICENSE)。

## 召回替代包分配

四所食堂约四百台洗碗机的替换包被召回时，从 `recall-impact` 影响清单出发，用 `plan-replacement` 生成可执行分配计划，再用 `execute-replacement` 把计划落成实体留货签单。计划默认东食堂优先、18 个合格包和 8 趟现场上限，逐台写明周五前可恢复与仍缺货原因；执行可中断续跑、支持两班并发而不重复占包，已发出的分配保持不变。流程与配额说明见 [召回替代包分配](docs/remediation.md)。
