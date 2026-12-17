import { useCallback, useEffect, useState } from "react";
import * as api from "../lib/api";
import type { GmailStatus } from "../lib/types";

const REASON_TEXT: Record<string, string> = {
  denied: "Bạn đã từ chối cấp quyền.",
  state: "Phiên kết nối không hợp lệ hoặc đã hết hạn, hãy thử lại.",
  token:
    "Google không trả refresh token. Hãy thu hồi quyền cũ của ứng dụng rồi kết nối lại.",
  scope: "Quyền được cấp không đủ (cần gmail.readonly).",
  key: "TOKEN_ENCRYPTION_KEY không hợp lệ. Sinh khóa mới bằng Fernet.generate_key(), đặt vào .env rồi chạy docker compose up -d --force-recreate backend.",
  network: "Backend không kết nối được tới Google. Kiểm tra mạng của Docker.",
  g_invalid_client:
    "Google không nhận client ID hoặc client secret. Kiểm tra GMAIL_MCP_CLIENT_ID và GMAIL_MCP_CLIENT_SECRET trong .env (không thừa khoảng trắng hay dấu nháy), rồi recreate backend.",
  g_invalid_grant:
    "Mã xác thực đã được dùng hoặc hết hạn. Đừng tải lại trang callback, hãy bấm Kết nối Gmail để làm lại từ đầu.",
  g_redirect_uri_mismatch:
    "GOOGLE_REDIRECT_URI không khớp với URI đã đăng ký trên Google Cloud.",
};

function reasonText(reason: string): string {
  if (REASON_TEXT[reason]) return REASON_TEXT[reason];
  if (reason.startsWith("g_")) {
    return `Google từ chối đổi mã (${reason.slice(2)}). Xem log backend để biết chi tiết.`;
  }
  return "Kết nối Gmail thất bại.";
}

function readBanner(): { ok: boolean; text: string } | null {
  const params = new URLSearchParams(window.location.search);
  const result = params.get("gmail");
  if (result === "connected")
    return {
      ok: true,
      text: "Đã kết nối Gmail. Bấm “Đồng bộ ngay” để bắt đầu.",
    };
  if (result === "error")
    return { ok: false, text: reasonText(params.get("reason") ?? "") };
  return null;
}

export function IntegrationsPage() {
  const [status, setStatus] = useState<GmailStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [banner] = useState(readBanner);

  const load = useCallback(async () => {
    try {
      setStatus(await api.gmailStatus());
      setError(null);
    } catch (e) {
      setError(api.errorText(e));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const running = status?.sync.running ?? false;
  useEffect(() => {
    if (!running) return;
    // Hỏi thưa dần (3s, tăng tới 10s) và tạm dừng khi tab bị ẩn để giảm số request
    let delay = 3000;
    let timer: number | undefined;
    const tick = async () => {
      if (!document.hidden) {
        await load();
        delay = Math.min(delay + 1000, 10000);
      }
      timer = window.setTimeout(() => void tick(), delay);
    };
    timer = window.setTimeout(() => void tick(), delay);
    return () => window.clearTimeout(timer);
  }, [running, load]);

  const onLocalhost = window.location.hostname === "localhost";

  const connect = async () => {
    setBusy(true);
    try {
      const { authorization_url } = await api.gmailConnect();
      window.location.href = authorization_url;
    } catch (e) {
      setError(api.errorText(e));
      setBusy(false);
    }
  };

  const syncNow = async () => {
    setBusy(true);
    try {
      await api.gmailSync();
      await load();
    } catch (e) {
      setError(api.errorText(e));
    } finally {
      setBusy(false);
    }
  };

  const resync = async () => {
    if (
      !window.confirm(
        "Đồng bộ lại toàn bộ sẽ xóa thư đã đồng bộ và tải lại từ đầu (mất vài phút đến vài chục phút). Tiếp tục?",
      )
    ) {
      return;
    }
    setBusy(true);
    try {
      await api.gmailResync();
      await load();
    } catch (e) {
      setError(api.errorText(e));
    } finally {
      setBusy(false);
    }
  };

  const disconnect = async () => {
    if (
      !window.confirm(
        "Ngắt kết nối Gmail? Quyền sẽ bị thu hồi và toàn bộ thư đã đồng bộ sẽ bị xóa khỏi hệ thống.",
      )
    ) {
      return;
    }
    setBusy(true);
    try {
      await api.gmailDisconnect();
      await load();
    } catch (e) {
      setError(api.errorText(e));
    } finally {
      setBusy(false);
    }
  };

  const sync = status?.sync;
  const percent =
    sync && sync.total > 0 ? Math.round((sync.done / sync.total) * 100) : 0;
  const btn = "rounded-md px-4 py-2 text-sm font-medium disabled:opacity-50";

  return (
    <div className="mx-auto h-full max-w-3xl space-y-4 overflow-y-auto p-4">
      {banner && (
        <p
          className={`rounded-md px-3 py-2 text-sm ${banner.ok ? "bg-emerald-50 text-emerald-800" : "bg-red-50 text-red-700"}`}
        >
          {banner.text}
        </p>
      )}
      {error && (
        <p className="rounded-md bg-red-50 px-3 py-2 text-sm text-red-700">
          {error}
        </p>
      )}

      <div className="space-y-3 rounded-xl border border-slate-200 bg-white p-4">
        <h2 className="text-lg font-semibold text-slate-800">
          Gmail (chỉ đọc)
        </h2>
        <p className="text-sm text-slate-500">
          Thư được đồng bộ vào kho tri thức để hỏi đáp có trích dẫn. Chỉ admin
          xem được nội dung thư (có thể đổi trong config/gmail_sync.yaml).
        </p>

        {status && !status.configured && (
          <p className="rounded-md bg-amber-50 px-3 py-2 text-sm text-amber-800">
            Chưa cấu hình GMAIL_MCP_CLIENT_ID, GMAIL_MCP_CLIENT_SECRET hoặc
            TOKEN_ENCRYPTION_KEY trong .env.
          </p>
        )}

        {status && !status.connected && (
          <>
            <button
              type="button"
              onClick={() => void connect()}
              disabled={busy || !status.configured || !onLocalhost}
              className={`${btn} bg-indigo-600 text-white hover:bg-indigo-700`}
            >
              Kết nối Gmail
            </button>
            {!onLocalhost && (
              <p className="text-xs text-amber-700">
                Chỉ kết nối được khi mở ứng dụng tại http://localhost:3000 trên
                máy chạy hệ thống (do redirect URI của Google).
              </p>
            )}
          </>
        )}

        {status?.connected && (
          <div className="space-y-3">
            {status.needs_reauth && (
              <p className="rounded-md bg-amber-50 px-3 py-2 text-sm text-amber-800">
                Quyền truy cập đã hết hạn hoặc bị thu hồi. Hãy kết nối lại.
              </p>
            )}
            <dl className="grid grid-cols-2 gap-2 text-sm">
              <dt className="text-slate-500">Số thread đã đồng bộ</dt>
              <dd className="text-slate-800">{status.thread_count}</dd>
              <dt className="text-slate-500">Lần đồng bộ gần nhất</dt>
              <dd className="text-slate-800">
                {status.last_sync_at
                  ? new Date(status.last_sync_at).toLocaleString("vi-VN")
                  : "Chưa có"}
              </dd>
              <dt className="text-slate-500">Kết quả</dt>
              <dd className="text-slate-800">
                {status.last_sync_status === "ok" && "Thành công"}
                {status.last_sync_status === "partial" && "Có lỗi một phần"}
                {status.last_sync_status === "error" && "Lỗi"}
                {!status.last_sync_status && "—"}
              </dd>
              <dt className="text-slate-500">Truy vấn</dt>
              <dd className="break-all font-mono text-xs text-slate-700">
                {status.query}
              </dd>
            </dl>
            {status.last_sync_error && (
              <p className="break-words rounded-md bg-red-50 px-3 py-2 text-xs text-red-700">
                {status.last_sync_error}
              </p>
            )}

            {sync?.running && (
              <div>
                <div className="mb-1 text-sm text-slate-600">
                  {sync.phase}
                  {sync.total > 0 && ` (${sync.done}/${sync.total})`}
                </div>
                <div className="h-2 overflow-hidden rounded bg-slate-200">
                  <div
                    className="h-2 bg-indigo-600 transition-all"
                    style={{ width: `${percent}%` }}
                  />
                </div>
              </div>
            )}
            {!sync?.running && sync && sync.remaining > 0 && (
              <p className="text-xs text-slate-500">
                Còn {sync.remaining} thread chưa xử lý, sẽ làm tiếp ở lần đồng
                bộ sau.
              </p>
            )}
            {!sync?.running && sync && sync.failed > 0 && (
              <p className="text-xs text-red-600">
                {sync.failed} thread lỗi
                {sync.first_error ? `: ${sync.first_error}` : ""}
              </p>
            )}

            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                onClick={() => void syncNow()}
                disabled={busy || running || status.needs_reauth}
                className={`${btn} bg-indigo-600 text-white hover:bg-indigo-700`}
              >
                Đồng bộ ngay
              </button>
              <button
                type="button"
                onClick={() => void resync()}
                disabled={busy || running || status.needs_reauth}
                className={`${btn} border border-slate-300 text-slate-700 hover:bg-slate-50`}
              >
                Đồng bộ lại toàn bộ
              </button>
              {status.needs_reauth && (
                <button
                  type="button"
                  onClick={() => void connect()}
                  disabled={busy || !onLocalhost}
                  className={`${btn} border border-indigo-300 text-indigo-700 hover:bg-indigo-50`}
                >
                  Kết nối lại
                </button>
              )}
              <button
                type="button"
                onClick={() => void disconnect()}
                disabled={busy || running}
                className={`${btn} border border-red-300 text-red-700 hover:bg-red-50`}
              >
                Ngắt kết nối và xóa dữ liệu thư
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
