# 留糕 · 社区糕点模具同轮发粘复测

桥南共享糕房的 4 名带教和压模手每周对新模片做脱模复核。纸表曾丢掉不同克重的同面团对照，换团后数据继续累计，模型低缺陷与实际上模条件也经常分别登记。留糕把两枚模片、原面团封签、质量分组和现场脱模见证连到同一放行卡。

```sh
cp .env.example .env
docker compose up -d --build --wait
docker compose exec -T backend python -m scripts.seed_demo
curl http://127.0.0.1:18631/health
```

网关 18631，API 19631，数据库 18131。参数在 `GET /openapi.json`，登录入口 `POST /auth/login`。主管 `admin/admin-wangxu-demo` 登模片和试验设计、签放行。值班 `operator/operator-wangxu-demo` 登面团、逐盘观测、实际脱模见证。审核 `viewer/viewer-wangxu-demo` 查读数及卡号。

1. 07:35 核对 `STUDY-Q2`，其中 `PRESS-A` 作对照，`PRESS-B` 作待测，目标脱模时点是压后 18 秒。
2. 开同一团封 `DOUGH-18` 的新轮，按 36–40 g 和 41–45 g 称面剂，每组用对照与待测模片各至少八件。
3. 每盘登记真实克重、样件号和是否黏脱。把另批面团或错区克重放错盘会拒绝。
4. worker 按每组统计。若任组无对照，则不能计算。候选发粘率比对照低 10 个百分点以上的概率须达到 .80。
5. 现场拍 `FACE-18`，核对原封签、干净模片及真实脱模 18 秒。主管见结果和见证后签模片卡。
6. 若复测中途用 `DOUGH-19` 添料，登记实际换团使完整轮次失效。历史统计仍可见，不能再用于签片。

在每个克重区，两组各用独立 Beta(1,1) 先验和发粘/干净计数更新，数值积分得到提升超过门限的后验概率。用候选后验 Beta-binomial 估算下一盘 12 件零粘的概率。演示结果独立于任何食用许可。

五容器为 Python 3.11/FastAPI、PostgreSQL、Redis、计算 worker、Nginx。源码在 `backend/domain`，库约束在 `backend/migrations`，幂等种子在 `backend/scripts/seed_demo.py`。角色和试验枚举见 `001_core.sql`、`020_same_dough_trials.sql`、`round_book.py` 和 `tray_samples.py`。本地安装 `backend/requirements.txt`，配置数据库、Redis、JWT 后于 `backend` 启动 `uvicorn main:app` 和 `python -m core.queue_worker`。许可证见 [LICENSE](LICENSE)。
