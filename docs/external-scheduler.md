# 用外部排程確保固定時間更新

GitHub Actions 內建的排程（`schedule`）**沒有準時保證**：實際執行常常延遲數十分鐘到數小時，偶爾整個漏跑。
如果希望收盤後在固定時間一定更新，做法是讓一個外部的排程服務，在指定時間呼叫 GitHub 的 API 觸發 workflow（`workflow_dispatch`）。
內建排程保留不動，當作備援。

整個設定約 10 分鐘，只做一次。

## 1. 建立只能觸發這個 workflow 的 GitHub Token

1. GitHub 右上角頭像 → **Settings** → 左側最下方 **Developer settings**
2. **Personal access tokens** → **Fine-grained tokens** → **Generate new token**
3. 設定：
   - **Token name**：`tw-portfolio-report-trigger`
   - **Expiration**：建議 1 年（到期前要重新產生並更新外部服務，見文末）
   - **Repository access**：**Only select repositories** → 只選 `tw-portfolio-report`
   - **Permissions** → **Repository permissions** → **Actions**：**Read and write**（其餘都維持 No access）
4. **Generate token**，把以 `github_pat_` 開頭的字串複製下來（只會顯示一次）

> 這個 token 只能操作這一個 repo 的 Actions，無法讀寫程式碼，即使外洩影響範圍也很小。外洩時到同一頁刪除即可。

## 2. 在 cron-job.org 建立排程

1. 註冊並登入 <https://cron-job.org>（免費方案即可）
2. 右上 **Create cronjob**
3. **COMMON** 頁籤：
   - **Title**：`持股日報 13:52`
   - **URL**：`https://api.github.com/repos/bstsai/tw-portfolio-report/actions/workflows/daily.yml/dispatches`
   - **Execution schedule**：選 **User-defined**
     - Days of week：勾選 週一～週五
     - Hours：`13`；Minutes：`52`
   - 右上時區選 **Asia/Taipei**
4. **ADVANCED** 頁籤：
   - **Request method**：`POST`
   - **Headers**（逐一新增）：

     | Key | Value |
     | --- | --- |
     | `Authorization` | `Bearer github_pat_你的token` |
     | `Accept` | `application/vnd.github+json` |
     | `X-GitHub-Api-Version` | `2022-11-28` |
     | `Content-Type` | `application/json` |

   - **Request body**：`{"ref":"main"}`
5. **Create**，再用 **Test run** 測試一次：回應應為 **HTTP 204**。
   接著到 GitHub 的 Actions 頁面，會看到一筆新的 `workflow_dispatch` 執行。

## 3. 建議的觸發時間

可以複製同一個 cronjob 改時間。法人與營收資料收盤後陸續公布，所以分幾次：

| 台灣時間 | 目的 |
| --- | --- |
| 13:52 | 收盤後先更新收盤價（法人尚未公布，頁面會沿用前一交易日並標示日期） |
| 15:37 | 補上較早公布的資料 |
| 16:52 | 上市、上櫃法人通常已齊全 |
| 18:17 | 最後一次補更新（營收、新聞） |

> 同一時間內若已有一筆執行在跑，workflow 設定了 `concurrency`，新的會排隊等前一筆完成，不會互相覆蓋。

## 4. 常見問題

- **回應 401 / 403**：token 貼錯、已過期，或 Permissions 沒有勾 Actions 的 Read and write。
- **回應 404**：URL 中的 repo 或 workflow 檔名打錯，或 token 沒有包含這個 repo。
- **回應 422**：`ref` 不是 `main`。
- **token 到期**：到期前 GitHub 會寄信。重新產生一組後，到 cron-job.org 每個 cronjob 的 Headers 更新 `Authorization` 即可。
- **假日**：排程只在週一～週五觸發。國定假日平日觸發時，頁面會顯示最近一個交易日資料，無害。
