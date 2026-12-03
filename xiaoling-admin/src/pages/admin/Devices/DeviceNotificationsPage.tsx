import { useState, useEffect, useCallback } from "react";
import PageMeta from "../../../components/common/PageMeta";
import {
  Table,
  TableBody,
  TableCell,
  TableHeader,
  TableRow,
  TableContainer,
} from "../../../components/ui/table";
import Badge from "../../../components/ui/badge/Badge";
import TableActionButton from "../../../components/ui/button/TableActionButton";
import { ConfirmModal } from "../../../components/ui/modal";
import Pagination from "../../../components/ui/pagination/Pagination";
import SpinnerTwo from "../../../components/ui/spinner/SpinnerTwo";
import {
  deviceService,
  DeviceNotification,
} from "../../../services/deviceService";
import { ApiError, getErrorMessage } from "../../../services/apiClient";
import { useDebouncedValue } from "../../../hooks/useDebouncedValue";
import { useFeedback } from "../../../hooks/useFeedback";
import { SearchIcon } from "../../../icons";
import { formatDateTime } from "../../../utils/date";

export default function DeviceNotificationsPage() {
  const [loading, setLoading] = useState(true);
  const [notifications, setNotifications] = useState<DeviceNotification[]>([]);
  const [totalCount, setTotalCount] = useState(0);
  const [forbidden, setForbidden] = useState(false);

  // 筛选条件
  const [statusFilter, setStatusFilter] = useState<string>("all");
  const [deviceIdFilter, setDeviceIdFilter] = useState<string>("");
  const debouncedDeviceId = useDebouncedValue(deviceIdFilter, 300);
  const [page, setPage] = useState<number>(1);
  const [pageSize, setPageSize] = useState<number>(20);

  // 重发状态
  const [resendingId, setResendingId] = useState<string | null>(null);
  const [notificationToResend, setNotificationToResend] = useState<DeviceNotification | null>(null);

  const [, setFeedback] = useFeedback();

  const fetchNotifications = useCallback(async () => {
    setLoading(true);
    setForbidden(false);
    try {
      const res = await deviceService.listNotifications({
        page,
        size: pageSize,
        device_id: debouncedDeviceId.trim() || undefined,
        status: statusFilter !== "all" ? statusFilter : undefined,
      });
      setNotifications(res.items || []);
      setTotalCount(res.total || 0);
    } catch (err: unknown) {
      if (err instanceof ApiError && err.code === 403) {
        setForbidden(true);
      }
      setFeedback({
        variant: "error",
        title: "获取通知列表失败",
        message: getErrorMessage(err, "请求失败"),
      });
    } finally {
      setLoading(false);
    }
  }, [page, pageSize, debouncedDeviceId, statusFilter, setFeedback]);

  useEffect(() => {
    fetchNotifications();
  }, [fetchNotifications]);

  const confirmResend = async () => {
    if (!notificationToResend || resendingId) return;
    const n = notificationToResend;
    setResendingId(n.id);
    try {
      await deviceService.resendNotification(n.id);
      setNotificationToResend(null);
      setFeedback({
        variant: "success",
        title: "已触发重发",
        message: `通知已重新加入投递队列（设备 ${n.device_id}）`,
      });
      await fetchNotifications();
    } catch (err: unknown) {
      setFeedback({
        variant: "error",
        title: "重发失败",
        message: getErrorMessage(err, "未能触发重发，请稍后重试"),
      });
    } finally {
      setResendingId(null);
    }
  };

  const getStatusBadge = (status: string) => {
    switch (status) {
      case "sent":
        return <Badge color="success">已发送</Badge>;
      case "pending":
        return <Badge color="warning">待发送</Badge>;
      case "failed":
        return <Badge color="error">发送失败</Badge>;
      default:
        return <Badge color="light">{status}</Badge>;
    }
  };

  return (
    <>
      <PageMeta title="通知管理 | 小灵" description="设备主动通知与下发管理" />

      <div className="space-y-5">
        <div className="rounded-2xl border border-gray-200 bg-white p-5 lg:p-6 dark:border-gray-800 dark:bg-white/[0.03]">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 mb-4">
            <h3 className="text-[15px] font-semibold text-gray-800 dark:text-white">
              通知管理
            </h3>

            <div className="flex flex-wrap items-center gap-3">
              <div className="relative w-48 sm:w-60">
                <span className="absolute inset-y-0 left-0 flex items-center pl-2.5 pointer-events-none text-gray-400">
                  <SearchIcon className="w-3.5 h-3.5" />
                </span>
                <input
                  type="text"
                  placeholder="搜索设备名称或 MAC..."
                  value={deviceIdFilter}
                  onChange={(e) => {
                    setDeviceIdFilter(e.target.value);
                    setPage(1);
                  }}
                  className="w-full pl-8 pr-3 py-1.5 text-[12.5px] rounded-lg border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800 text-gray-800 dark:text-gray-200 placeholder-gray-400 focus:outline-none focus:border-brand-500"
                />
              </div>

              <select
                value={statusFilter}
                onChange={(e) => {
                  setStatusFilter(e.target.value);
                  setPage(1);
                }}
                className="px-3 py-1.5 text-[12.5px] rounded-lg border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800 text-gray-800 dark:text-gray-200 focus:outline-none focus:border-brand-500 cursor-pointer"
              >
                <option value="sent">已发送</option>
                <option value="pending">待发送</option>
                <option value="failed">发送失败</option>
                <option value="all">全部</option>
              </select>
            </div>
          </div>

          {loading ? (
            <div className="flex justify-center py-12">
              <SpinnerTwo />
            </div>
          ) : notifications.length === 0 ? (
            <div className="text-center py-12 text-[13px] text-gray-400 border border-dashed border-gray-200 dark:border-gray-800 rounded-xl">
              {forbidden ? "当前角色无权查看该模块数据" : "暂无通知记录"}
            </div>
          ) : (
            <>
              <TableContainer>
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableCell isHeader>设备名称</TableCell>
                      <TableCell isHeader>设备 MAC</TableCell>
                      <TableCell isHeader>客户端标识</TableCell>
                      <TableCell isHeader>分类</TableCell>
                      <TableCell isHeader>消息内容</TableCell>
                      <TableCell isHeader>状态</TableCell>
                      <TableCell isHeader>创建时间</TableCell>
                      <TableCell isHeader>操作</TableCell>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {notifications.map((n) => (
                      <TableRow key={n.id}>
                        <TableCell className="max-w-[160px]">
                          <span className="block truncate" title={n.device_name}>
                            {n.device_name || "-"}
                          </span>
                        </TableCell>
                        <TableCell tabular className="whitespace-nowrap">
                          {n.device_id}
                        </TableCell>
                        <TableCell tone="muted">
                          {n.device_client_id || "-"}
                        </TableCell>
                        <TableCell tone="muted">
                          {n.category || "broadcast"}
                        </TableCell>
                        <TableCell className="max-w-[320px]">
                          <p className="line-clamp-2" title={n.message}>
                            {n.message}
                          </p>
                        </TableCell>
                        <TableCell>
                          {getStatusBadge(n.status)}
                        </TableCell>
                        <TableCell tone="muted" tabular className="whitespace-nowrap">
                          {formatDateTime(n.created_at)}
                        </TableCell>
                        <TableCell className="whitespace-nowrap">
                          {n.status === "failed" ? (
                            <TableActionButton
                              tone="primary"
                              disabled={resendingId === n.id}
                              title="重新发送此通知"
                              onClick={() => setNotificationToResend(n)}
                            >
                              {resendingId === n.id ? "发送中" : "重发"}
                            </TableActionButton>
                          ) : (
                            <span className="text-gray-400 dark:text-gray-500">-</span>
                          )}
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </TableContainer>

              <Pagination
                total={totalCount}
                page={page}
                pageSize={pageSize}
                onPageChange={setPage}
                onPageSizeChange={(nextSize) => {
                  setPageSize(nextSize);
                  setPage(1);
                }}
              />
            </>
          )}
        </div>
      </div>

      <ConfirmModal
        isOpen={!!notificationToResend}
        onClose={() => !resendingId && setNotificationToResend(null)}
        onConfirm={confirmResend}
        variant="primary"
        title="确认重新发送通知？"
        loading={resendingId !== null}
        loadingText="正在发送..."
        description={
          <>
            确定要向设备{" "}
            <span className="font-semibold text-gray-900 dark:text-white">
              {notificationToResend?.device_name
                ? `${notificationToResend.device_name} (${notificationToResend.device_id})`
                : notificationToResend?.device_id}
            </span>{" "}
            重新下发该主动通知吗？
          </>
        }
      />
    </>
  );
}
