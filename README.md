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
2. 开同一团封 `DOUGH-18` 的新轮。每个克重区把**同团、同克重区**的两件面剂先登记成一对（`POST /rounds/{code}/pairs`）：一件挂 `PRESS-A` 基线臂、一件挂 `PRESS-B` 待测臂，逐件登记真实克重和样件号，**先登记成对、再分别压**。
3. 压后逐臂登记发粘判定：`POST /rounds/{code}/pairs/{pair_code}/outcomes`（别名 `/press`；旧 `/rounds/{code}/trays` 用已登记样件号提交时会自动并入配对生命周期）。同一对的两次判定齐全后该对才是 `complete` 有效对；把另批面团、错区克重或与臂不符的模片放进配对会拒绝。
4. 一对只压了一件就中断，恢复时对原对提交补做申请 `POST /rounds/{code}/pairs/{pair_code}/redo`（可随申请带上另取的两件新面剂，也可先发空替换对再用 `/pairs/{new_code}/pieces` 补登）：原对立即置 `void`，其全部记录（包括原对迟到的脱模记录）标记 `archived` 只留档、不进统计；系统另发一个 `redo_of` 指向原对的新对。两人同时提交同一对的补做申请时，轮次行锁 + 原对行锁 + `press_pairs.redo_of` 部分唯一索引保证**只发一对新的**，后到的申请登记留痕并幂等返回同一个替换对。
5. 每个克重区至少凑齐**八个有效对**才能 `POST /rounds/{code}/compare`；worker 按每对的两次发粘判定汇总两臂发粘/干净计数，任区不足八对（或某臂无判定）直接 409。候选发粘率比对照低**逾 10 个百分点**的后验概率须达到 `.80`，主管才可以签片。
6. 现场拍 `FACE-18`，核对原封签、干净模片及真实脱模 18 秒。主管见结果和见证后签模片卡（`/witness`、`/release`）。
7. 若复测中途用 `DOUGH-19` 添料，登记实际换团（`/contamination`）使完整轮次失效（`phase='void'`）。历史统计仍可见（`GET /rounds/{code}/compare` 的 `valid=false`），不能再用于签片。

在每个克重区，统计只取 `press_pairs.status='complete'` 且 `trial_pieces.archived=false` 的配对判定；两组各用独立 Beta(1,1) 先验和发粘/干净计数更新，数值积分得到提升超过门限（`p_baseline - p_candidate > 0.10`）的后验概率。用候选后验 Beta-binomial 估算下一盘 12 件零粘的概率。演示结果独立于任何食用许可。

配对工作流的表结构在 `backend/migrations/040_pair_workflow.sql`（`press_pairs`、`pair_redo_applications`、`trial_pieces` 配对/归档列、`band_posteriors.valid_pairs`），领域逻辑在 `backend/domain/pair_book.py` 与 `domain/pair_routes.py`，统计口径在 `domain/matched_estimation.py`。

验证方式（需要一个 PostgreSQL；本地可用 `127.0.0.1:18131`，账号口令同 `.env.example`）：

```sh
cd backend
DATABASE_URL=postgresql://wangxu:wangxu-local-only@127.0.0.1:18131/wangxu \
REDIS_URL=redis://127.0.0.1:6379/0 PROJECT_ID=wangxu-0052 \
JWT_SECRET=local-demo-change-this-jwt-key-at-deployment \
python -m pytest tests/
```

端到端情节脚本（含双线程同时提交同一对补做、迟到记录归档、八对门槛、.80 把握、见证签卡与换团失效）：先按上面的 compose 起栈并执行 `python -m scripts.seed_demo`、确保 worker 在跑，然后

```sh
API_BASE=http://127.0.0.1:18631 python -m scripts.demo_pair_flow   # 经网关
# 或直连 API：API_BASE=http://127.0.0.1:19631 python -m scripts.demo_pair_flow
```

五容器为 Python 3.11/FastAPI、PostgreSQL、Redis、计算 worker、Nginx。源码在 `backend/domain`，库约束在 `backend/migrations`，幂等种子在 `backend/scripts/seed_demo.py`，端到端情节在 `backend/scripts/demo_pair_flow.py`，配对规则测试在 `backend/tests/test_pair_workflow.py`。角色和试验枚举见 `001_core.sql`、`020_same_dough_trials.sql`、`040_pair_workflow.sql`、`round_book.py`、`pair_book.py` 和 `tray_samples.py`。本地安装 `backend/requirements.txt`，配置数据库、Redis、JWT 后于 `backend` 启动 `uvicorn main:app` 和 `python -m core.queue_worker`。许可证见 [LICENSE](LICENSE)。
