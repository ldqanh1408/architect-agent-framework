<p align="center">
  <img src="assets/brand/banner.svg" alt="Architect Agent Framework" width="100%">
</p>

# Architect Agent Framework v1.0.0

**Tài liệu kiến trúc phần mềm bám sát mã nguồn và đặc tả, có quy trình phê duyệt và kiểm chứng khép kín.**

[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE) [![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-blue.svg)](pyproject.toml) [![Maintained by Kyanor Team](https://img.shields.io/badge/maintained%20by-Kyanor%20Team-0f172a.svg)](NOTICE)

[English](README.md) · [简体中文](README.zh-CN.md) · [Website sản phẩm](https://ldqanh1408.github.io/architect-agent-framework-landing/) · [Chạy lần đầu](docs/operator/FIRST_RUN.md) · [Cài đặt](docs/operator/INSTALL.md) · [Cấu hình Model](docs/operator/RAIL_CONFIGURATION.md) · [Đóng góp](CONTRIBUTING.md) · [Hỗ trợ](SUPPORT.md) · [FAQ](docs/operator/FAQ.md)

Architect Agent Framework (AAF) biến mã nguồn, lược đồ, sơ đồ và tài liệu đặc tả (SRS) thành không gian tài liệu kiến trúc Markdown (`architecture/`) có thể rà soát và kiểm chứng ngoại tuyến. AAF chạy dưới dạng CLI (`architect-runtime` / `architect-cli`), máy chủ MCP 11 công cụ và hook bảo vệ phạm vi ghi trên host coding-agent của bạn — không cần tài khoản, không telemetry.

### Quy trình End-to-End (Stage 0 → Stage 4)

```mermaid
flowchart LR
    S0["Stage 0<br/>Khảo sát & Làm rõ"]
    S1["Stage 1<br/>Thu thập & Kiểm toán"]
    S2["Stage 2<br/>Lập cây & Phê duyệt"]
    S3["Stage 3<br/>Soạn thảo Song song"]
    S4["Stage 4<br/>Kiểm chứng & Biên nhận"]
    C["/architect-change<br/>Mở lại theo Drift"]

    S0 -->|"DP-01 Domain<br/>Context · Ngôn ngữ"| S1
    S1 -->|"Độ phủ C1..C6<br/>Kiểm toán độc lập"| S2
    S2 -->|"DP-TASK · Cây 6 Band<br/>Cổng approve_tree"| S3
    S3 -->|"Wave theo Host<br/>Job Lease 1 lần"| S4
    S4 -.->|"Nguồn thay đổi"| C
    C -.->|"Chỉ lát cắt bị ảnh hưởng"| S3
```

| Giai đoạn | Việc thực hiện | Cổng chặn Fail-Closed | Đầu ra cụ thể |
|---|---|---|---|
| **Stage 0 · Khảo sát & Làm rõ** | Quét nguồn thành facts cấu trúc; xếp hạng domain skill đa cluster (`DP-01`) | Xác nhận bounded contexts & ngôn ngữ tài liệu (`/architect-clarify`) | `.aaf/project-passport.json`, `source-facts.json` |
| **Stage 1 · Thu thập & Kiểm toán** | Phân tích mã nguồn, schema, sơ đồ & SRS vào ledger chuẩn; đo phủ C1–C6 | `harvest-auditor-agent` kiểm chứng nguyên văn trích dẫn trên đĩa | `canonical-architecture-ledger.json`, `coverage-ledger.json` |
| **Stage 2 · Lập cây & Phê duyệt** | Giải cây 6 band, kích hoạt task skill tương thích (`DP-TASK`), gán clause & form | Duyệt có cấu trúc `approve_tree` gắn mã băm kế hoạch (`/architect-approve`) | `tree-preview.json`, `plan-allocation.json` |
| **Stage 3 · Soạn thảo Song song** | Host điều phối các wave song song tới agent chuyên trách kèm lease dùng 1 lần | Khóa phạm vi ghi PathGuard; cấm ghi ngoài lease | Các trang Markdown `architecture/00-plan/` → `04-delivery/` |
| **Stage 4 · Kiểm chứng & Biên nhận** | Phản biện độc lập, kiểm DAG/vòng lặp & kéo theo trích dẫn (`DP-CITE`) | Chữ ký Ed25519 xác minh ngoại tuyến toàn bộ tài liệu & anchor | `architecture/RUN-REPORT.md`, biên nhận ký số |

**Trạng thái:** `1.0.0` pre-release. Cả 12 harness descriptor đều ở mức `supported_unverified` (đã kiểm tra call shape bằng contract test; `host_verified: false` cho tới khi có phiên T3 lưu trữ). Claude Code (`claude`) và DeepSeek Harness (`dsh`) là hai host tích hợp chính. Xem [Ma trận hỗ trợ](docs/operator/SUPPORT_MATRIX.md), [Giới hạn host](docs/operator/HOST_LIMITS.md) và [Hướng dẫn người dùng](docs/USER_GUIDE.md).

---

## 1. Bắt đầu nhanh

Dùng Python 3.12 trở lên và một host coding-agent. Từ thư mục checkout, tạo môi trường ảo rồi cài runtime.

```bash
git clone https://github.com/ldqanh1408/architect-agent-framework.git
cd architect-agent-framework
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.lock.txt
python -m pip install --no-deps -e .
```

Trên PowerShell, kích hoạt bằng `.\.venv\Scripts\Activate.ps1`.

Với Claude Code, mở dự án và chạy `claude --plugin-dir /absolute/path/to/architect-agent-framework` từ môi trường đã kích hoạt (trên Windows, đảm bảo `python3` trỏ vào môi trường ảo thay vì alias của Microsoft Store). Với DeepSeek Harness, xem trước và cài đăng ký cấp máy:

```bash
architect-runtime install --harness dsh --dry-run
architect-runtime install --harness dsh
```

Khởi động lại DSH sau khi cài. Giữ checkout và môi trường ở đường dẫn đã cài. Với dự án có mã nguồn (ngoài tài liệu SRS thuần), cài thêm [CodeGraph v1.6.5](docs/operator/INSTALL.md#source-code-harvesting) và đặt `AAF_CODEGRAPH_BIN`. Các host khác cần cấu hình MCP hoặc plugin theo hướng dẫn [Harness Onboarding](docs/operator/HARNESS_ONBOARDING.md) và [Cài đặt](docs/operator/INSTALL.md).

Trong host đã cấu hình, mở dự án và chạy `/architect-onboard`, sau đó `/architect-design "Lập kiến trúc hệ thống"`. Làm theo các câu hỏi có cấu trúc để làm rõ và duyệt kế hoạch. Dùng `/architect-verify` khi hoàn tất (hoặc `/architect-verify --code <dir>` để đối chiếu mã nguồn) và `/architect-change` khi nguồn thay đổi.

---

## 2. Ví dụ HealthGrid

[![Xem trước video giới thiệu HealthGrid](examples/healthgrid_portfolio/healthgrid-video-preview.jpg)](examples/healthgrid_portfolio/healthgrid_aaf_launch_16x9.mp4)

**[Xem video giới thiệu HealthGrid](examples/healthgrid_portfolio/healthgrid_aaf_launch_16x9.mp4)** (5 phút 33 giây, 1920×1080, 16:9, ~27,7 MB)

Xem [HealthGrid portfolio](examples/healthgrid_portfolio/README.md), [đặc tả](examples/healthgrid_portfolio/HealthGrid_SRS.md), [cây dự kiến](examples/healthgrid_portfolio/STAGE2-TREE-PREVIEW.md) và [bản snapshot JSON](examples/healthgrid_portfolio/stage2-tree-plan.json). Bản mẫu dừng sau khi duyệt Stage 2 với **3.036 trang dự kiến**, **19.249 mục**, **759 batch ghi nhận**, **54 domain skill**, **165 task skill**, **8 bounded context** và **113 ứng viên bị bỏ qua** (**0 trang Stage 3 đã viết**).

---

## 3. Các chế độ quyết định

AAF hỗ trợ hai nhánh quyết định: **Rail B** (agent phản biện của host hoặc lựa chọn có cấu trúc của người dùng — không cần API key, AAF không gọi mạng ra ngoài) và **Rail A** (mô hình quyết định tự động tùy chọn: `jev` hoặc `openai-compatible`). Ở chế độ mặc định `auto`, runtime dùng Rail B khi chưa có khóa quyết định. Có thể đặt `architect-runtime config set decision-rail b` để chọn Rail B. Xem [hướng dẫn cấu hình](docs/operator/RAIL_CONFIGURATION.md).

---

## 4. Lệnh gạch chéo, Agent chuyên trách & Hỗ trợ Harness

### 7 lệnh gạch chéo (`commands/`)

| Lệnh | Công dụng |
|---|---|
| `/architect` | Xem trạng thái dự án, liệt kê skill root/frame hoặc định tuyến yêu cầu (chỉ đọc) |
| `/architect-onboard` | Kiểm tra thư mục, đếm file nguồn, liệt kê file bị bỏ qua và tùy chọn cập nhật `.gitignore` |
| `/architect-clarify` | Làm rõ yêu cầu sơ bộ thành đặc tả có cấu trúc trước khi thiết kế |
| `/architect-design` | Chạy quy trình thiết kế kiến trúc (`[goal] [--profile seed\|minimal\|standard\|maximal\|portfolio]`) |
| `/architect-approve` | Tiếp tục phê duyệt cây Stage 2 đang chờ bằng lựa chọn có cấu trúc |
| `/architect-verify` | Kiểm chứng ngoại tuyến các gate & biên nhận Ed25519, hoặc `--code <dir>` để kiểm toán mã nguồn |
| `/architect-change` | Phát hiện source drift, đánh giá ảnh hưởng và chỉ mở lại các trang bị tác động |

### 7 agent chuyên trách (`agents/`)

`architect-leader` (chỉ điều phối, không tự viết trang), `requirement-clarifier-agent` (Stage 0), `harvester-analyst-agent` & `harvest-auditor-agent` (Stage 1 thu thập & kiểm toán độc lập), `system-architect-agent` (Stage 2–3 lập cây & soạn thảo), `spec-critic-agent` & `consistency-auditor-agent` (Stage 4 phản biện, review Rail B & kiểm tra nhất quán).

### 12 Harness Descriptors (`contracts/harnesses/`)

`contracts/harnesses/` khai báo 12 harness descriptors, toàn bộ ở trạng thái **`supported_unverified`** (`host_verified: false` cho tới khi có bằng chứng T3 lưu trữ). Cả 10 harness song song đều để host tự điều phối độ song song (`max_parallel: null`; chỉ cần đặt `AAF_MAX_PARALLEL` nếu bạn muốn giới hạn thủ công), còn 2 harness trực tiếp (`generic`, `opencode`) giữ `max_parallel: 1`. Xem [SUPPORT_MATRIX.md](docs/operator/SUPPORT_MATRIX.md) và [HOST_LIMITS.md](docs/operator/HOST_LIMITS.md).

| Harness | ID | Trạng thái | Cơ chế Dispatch | Ghi chú tích hợp |
|---|---|---|---|---|
| **DeepSeek Harness** | `dsh` | `supported_unverified` | `script_parallel` (`workflow`, host-managed) | Cordis plugin dưới `integrations/dsh/` |
| **Claude Code** | `claude` | `supported_unverified` | `native_parallel` (`Task`, host-managed) | `.claude-plugin/plugin.json`, `.mcp.json`, `hooks/hooks.json` |
| **Google Antigravity** | `antigravity` | `supported_unverified` | `native_parallel` (`invoke_subagent`, host-managed) | [Đăng ký MCP bằng `agy`](docs/operator/HARNESS_ONBOARDING.md#google-antigravity) |
| **OpenAI Codex CLI** | `codex` | `supported_unverified` | `native_parallel` (`spawn_agent`, host-managed) | `.codex-plugin/plugin.json`, `codex.mcp.json` |
| **Cursor** | `cursor` | `supported_unverified` | `native_parallel` (`Task`, host-managed) | [Cấu hình MCP thủ công](docs/operator/HARNESS_ONBOARDING.md) |
| **Oh My Pi CLI** | `omp` | `supported_unverified` | `native_parallel` (`task`, host-managed) | [Cấu hình MCP thủ công](docs/operator/HARNESS_ONBOARDING.md) |
| **Nous Research Hermes** | `hermes` | `supported_unverified` | `native_parallel` (`delegate_task`, host-managed) | [Cấu hình MCP thủ công](docs/operator/HARNESS_ONBOARDING.md) |
| **Kilo Code CLI** | `kilocode` | `supported_unverified` | `native_parallel` (`new_task`, host-managed) | [Cấu hình MCP thủ công](docs/operator/HARNESS_ONBOARDING.md) |
| **OpenClaw** | `openclaw` | `supported_unverified` | `native_parallel` (`sessions_spawn`, host-managed) | [Cấu hình MCP thủ công](docs/operator/HARNESS_ONBOARDING.md) |
| **Pi Coding Agent** | `pi` | `supported_unverified` | `native_parallel` (`subagent`, host-managed) | [Cấu hình MCP thủ công](docs/operator/HARNESS_ONBOARDING.md) |
| **OpenCode** | `opencode` | `supported_unverified` | `direct` (max 1) | [Cấu hình MCP thủ công](docs/operator/HARNESS_ONBOARDING.md) |
| **Generic Host** | `generic` | `supported_unverified` | `direct` (max 1) | Chạy tuần tự qua `architect_job_complete` |

### Cấu hình MCP mẫu

```json
{
  "mcpServers": {
    "architect-runtime": {
      "command": "architect-runtime",
      "args": ["mcp", "--harness", "<id>"]
    }
  }
}
```

---

## 5. Dữ liệu rời khỏi máy & Quyền riêng tư

- **Rail B (hoặc không có `AAF_DECISION_API_KEY`):** AAF **không gửi bất kỳ kết nối mạng nào ra ngoài**.
- **Rail A:** AAF chỉ gửi câu hỏi lựa chọn đóng và trích dẫn bằng chứng đã quét/che secret (tối đa `120,000` ký tự) tới endpoint quyết định đã cấu hình (`https://api.typesafe.ai/v1/systemone` hoặc loopback cho `jev`; `https://` hoặc loopback cho `openai-compatible`). Văn bản worker/reviewer đi qua harness bạn đang chạy theo chính sách của harness đó. Xem [PRIVACY.md](PRIVACY.md) và [docs/operator/DATA.md](docs/operator/DATA.md).

---

## 6. Mức đọc Ngôn ngữ, CodeGraph & Kiểm thử CI

- **11 ngôn ngữ mức `framework`:** C#, Go, Java, JavaScript, Kotlin, PHP, Python, Ruby, Rust, Swift, TypeScript (`codegraph 1.6.5` + `ast-grep-py 0.51.3`).
- **3 ngôn ngữ mức `cấu trúc`:** C, C++, Lua; cùng đầy đủ định dạng SQL DDL, OpenAPI/AsyncAPI/JSON Schema/Avro, Protobuf, GraphQL, Dockerfile, Markdown/RST, Mermaid, PlantUML, Kubernetes/Compose, Terraform/HCL và HTML/SFC. Bảng chi tiết đồng bộ tự động nằm trong [README.md](README.md).
- **CodeGraph v1.6.5:** cần cho Stage 1 khi đọc mã nguồn (workspace thuần SRS/schema không bắt buộc); cài thủ công và chỉ định qua `AAF_CODEGRAPH_BIN` hoặc `PATH`.
- **Contract suy diễn động từ `exported_skills/`:** `document-tree`, `page-classes` và `evidence-vocabulary` được lắp ghép trực tiếp từ `skill-contract.yml`, `workspace-template.yml` và `exported_skills/_shared/contracts/base-skill-contract.yml` (không trùng lặp file tĩnh trong `contracts/`).

```bash
# Kiểm tra nhanh lint, mypy, generators, contracts, import boundaries và DSH plugin
python scripts/dev_check.py

# Kiểm tra đầy đủ build tái lập + T1/T2 offline (không cần API key)
python scripts/dev_check.py --full

# Kiểm chứng biên nhận ngoại tuyến (chỉ đọc)
architect-runtime verify .
```

---

## 7. Gỡ cài đặt & Bản quyền

- **Claude Code:** `/plugin uninstall architect-agent-framework`
- **DeepSeek Harness (`dsh`):** `architect-runtime install --harness dsh --uninstall`
- **Standalone / wheel:** xóa `~/.architect` và `pip uninstall architect-agent-framework` (không bao giờ đụng tới thư mục `architecture/` của dự án).

Giấy phép MIT — Copyright (c) 2026 **Kyanor Team**. Xem [LICENSE](LICENSE), [NOTICE](NOTICE), [CONTRIBUTING.md](CONTRIBUTING.md), [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md), [SECURITY.md](SECURITY.md), [SUPPORT.md](SUPPORT.md) và [PRIVACY.md](PRIVACY.md).
