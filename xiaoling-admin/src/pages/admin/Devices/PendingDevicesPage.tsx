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
import Button from "../../../components/ui/button/Button";
import { Modal, ConfirmModal } from "../../../components/ui/modal";
import Input from "../../../components/form/input/InputField";
import Label from "../../../components/form/Label";
import Badge from "../../../components/ui/badge/Badge";
import TableActionButton from "../../../components/ui/button/TableActionButton";
import Pagination from "../../../components/ui/pagination/Pagination";
import SpinnerTwo from "../../../components/ui/spinner/SpinnerTwo";
import {
  deviceService,
  PendingDevice,
} from "../../../services/deviceService";
import {
  aiService,
  AgentItem,
  pickActiveAgents,
  pickDefaultAgentId,
} from "../../../services/aiService";
import { ApiError, getErrorMessage } from "../../../services/apiClient";
import { useDebouncedValue } from "../../../hooks/useDebouncedValue";
import { useFeedback } from "../../../hooks/useFeedback";
import { SearchIcon } from "../../../icons";
import { formatDateTime } from "../../../utils/date";

export default function PendingDevicesPage() {
  const [loading, setLoading] = useState(true);
  const [pendingDevices, setPendingDevices] = useState<PendingDevice[]>([]);
  const [totalDevices, setTotalDevices] = useState(0);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const [agents, setAgents] = useState<AgentItem[]>([]);
  const [searchTerm, setSearchTerm] = useState("");
  const debouncedSearchTerm = useDebouncedValue(searchTerm, 300);
  const [forbidden, setForbidden] = useState(false);

  // 配对激活弹窗
  const [isRadarBindModalOpen, setIsRadarBindModalOpen] = useState(false);
  const [targetPendingDevice, setTargetPendingDevice] = useState<PendingDevice | null>(null);
  const [radarName, setRadarName] = useState("");
  const [radarAgentId, setRadarAgentId] = useState<string>("");
  const [isSubmitting, setIsSubmitting] = useState(false);

  // 拒绝确认弹窗
  const [rejectTarget, setRejectTarget] = useState<PendingDevice | null>(null);
  const [isRejecting, setIsRejecting] = useState(false);

  const [, setFeedback] = useFeedback();

  const fetchPendingDevices = useCallback(async () => {
    setForbidden(false);
    try {
      const [res, agentsRes] = await Promise.all([
        deviceService.listPendingDevices(page, pageSize, debouncedSearchTerm),
        aiService.listAgents({ page: 1, size: 200 }),
      ]);
      setPendingDevices(res.items || []);
      setTotalDevices(res.total || 0);
      setAgents(pickActiveAgents(agentsRes.items || []));
    } catch (err: unknown) {
      if (err instanceof ApiError && err.code === 403) {
        setForbidden(true);
      }
      setFeedback({
        variant: "error",
        title: "获取待配对设备失败",
        message: getErrorMessage(err, "请求失败"),
      });
    } finally {
      setLoading(false);
    }
  }, [page, pageSize, debouncedSearchTerm, setFeedback]);

  useEffect(() => {
    fetchPendingDevices();
    const interval = setInterval(fetchPendingDevices, 5000);
    return () => clearInterval(interval);
  }, [fetchPendingDevices]);

  const handleOpenRadarBind = (pendingDev: PendingDevice) => {
    setTargetPendingDevice(pendingDev);
    setRadarName("");
    setRadarAgentId(pickDefaultAgentId(agents));
    setIsRadarBindModalOpen(true);
  };

  const handleRadarBindSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!targetPendingDevice || isSubmitting) return;
    if (!radarAgentId) {
      setFeedback({
        variant: "error",
        title: "参数校验失败",
        message: "请选择设备关联的智能体",
      });
      return;
    }

    setIsSubmitting(true);
    try {
      await deviceService.bindDevice({
        bind_code: targetPendingDevice.bind_code,
        device_id: targetPendingDevice.device_id,
        client_id: targetPendingDevice.client_id,
        name: radarName.trim(),
        agent_id: radarAgentId,
      });
      setIsRadarBindModalOpen(false);
      setFeedback({
        variant: "success",
        title: "设备绑定成功",
        message: `设备 ${targetPendingDevice.device_id} 已激活`,
      });
      fetchPendingDevices();
    } catch (err: unknown) {
      setFeedback({
        variant: "error",
        title: "绑定失败",
        message: getErrorMessage(err, "未能绑定该设备，请确认验证码或 MAC 是否准确"),
      });
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleConfirmReject = async () => {
    if (!rejectTarget || isRejecting) return;
    setIsRejecting(true);
    try {
      await deviceService.rejectDevice(rejectTarget.device_id);
      setFeedback({
        variant: "success",
        title: "已拒绝该设备",
        message: `设备 ${rejectTarget.device_id} 已设为停用`,
      });
      setRejectTarget(null);
      fetchPendingDevices();
    } catch (err: unknown) {
      setFeedback({
        variant: "error",
        title: "拒绝失败",
        message: getErrorMessage(err, "未能拒绝该设备，请重试"),
      });
    } finally {
      setIsRejecting(false);
    }
  };

  return (
    <>
      <PageMeta title="待配对设备 | 小灵" description="硬件待配对设备实时雷达与快速激活" />

      <div className="space-y-5">
        <div className="rounded-2xl border border-gray-200 bg-white p-5 lg:p-6 dark:border-gray-800 dark:bg-white/[0.03]">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 mb-4">
            <div className="flex items-center gap-2">
              <span className="w-2 h-2 rounded-full bg-amber-500 animate-ping" />
              <h3 className="text-[15px] font-semibold text-gray-800 dark:text-white">
                待配对设备
              </h3>
            </div>

            <div className="flex items-center gap-3">
              <div className="relative w-48 sm:w-60">
                <span className="absolute inset-y-0 left-0 flex items-center pl-2.5 pointer-events-none text-gray-400">
                  <SearchIcon className="w-3.5 h-3.5" />
                </span>
                <input
                  type="text"
                  placeholder="搜索 MAC 或验证码..."
                  value={searchTerm}
                  onChange={(e) => {
                    setSearchTerm(e.target.value);
                    setPage(1);
                  }}
                  className="w-full pl-8 pr-3 py-1.5 text-[12.5px] rounded-lg border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800 text-gray-800 dark:text-gray-200 placeholder-gray-400 focus:outline-none focus:border-brand-500"
                />
              </div>

              <button
                type="button"
                onClick={fetchPendingDevices}
                className="px-3.5 py-1.5 rounded-lg border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800 hover:bg-gray-50 dark:hover:bg-gray-700 text-gray-700 dark:text-gray-200 text-[12.5px] font-medium transition shrink-0 cursor-pointer"
              >
                刷新
              </button>
            </div>
          </div>

          {loading ? (
            <div className="flex justify-center py-10">
              <SpinnerTwo />
            </div>
          ) : pendingDevices.length === 0 ? (
            <div className="text-center py-12 text-[13px] text-gray-400 border border-dashed border-gray-200 dark:border-gray-800 rounded-xl">
              {forbidden
                ? "当前角色无权查看该模块数据"
                : searchTerm
                  ? "未找到匹配的待配对设备"
                  : "暂无待配对设备"}
            </div>
          ) : (
            <>
              <TableContainer>
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableCell isHeader>设备 MAC</TableCell>
                      <TableCell isHeader>客户端标识</TableCell>
                      <TableCell isHeader>硬件类型</TableCell>
                      <TableCell isHeader>IP 地址</TableCell>
                      <TableCell isHeader>配对验证码</TableCell>
                      <TableCell isHeader>申请时间</TableCell>
                      <TableCell isHeader>操作</TableCell>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {pendingDevices.map((p) => (
                      <TableRow key={p.device_id}>
                        <TableCell tabular className="whitespace-nowrap">
                          <div className="flex items-center gap-2">
                            <span
                              className={`w-2 h-2 rounded-full shrink-0 ${
                                p.is_online ? "bg-amber-500 animate-pulse" : "bg-gray-300 dark:bg-gray-600"
                              }`}
                              title={p.is_online ? "当前正在探测" : "离线"}
                            />
                            <span>{p.device_id}</span>
                          </div>
                        </TableCell>
                        <TableCell className="max-w-[180px]">
                          <span className="block truncate" title={p.client_id}>
                            {p.client_id || "-"}
                          </span>
                        </TableCell>
                        <TableCell tone="muted">
                          {p.board_type || "-"}
                        </TableCell>
                        <TableCell tone="muted" tabular className="whitespace-nowrap">
                          {p.last_ip || "-"}
                        </TableCell>
                        <TableCell tabular>
                          <Badge color="warning">{p.bind_code}</Badge>
                        </TableCell>
                        <TableCell tone="muted" tabular className="whitespace-nowrap">
                          {formatDateTime(p.created_at)}
                        </TableCell>
                        <TableCell className="whitespace-nowrap">
                          <div className="inline-flex items-center gap-1.5">
                            <TableActionButton
                              tone="primary"
                              title="立即配对激活"
                              onClick={() => handleOpenRadarBind(p)}
                            >
                              配对
                            </TableActionButton>
                            <TableActionButton
                              tone="danger"
                              title="拒绝并设为停用"
                              onClick={() => setRejectTarget(p)}
                            >
                              拒绝
                            </TableActionButton>
                          </div>
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </TableContainer>

              <Pagination
                total={totalDevices}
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

      {/* 激活绑定弹窗 */}
      <Modal
        isOpen={isRadarBindModalOpen}
        onClose={() => !isSubmitting && setIsRadarBindModalOpen(false)}
        className="max-w-md p-6"
      >
        <div className="space-y-4">
          <div className="border-b border-gray-100 dark:border-gray-800 pb-3">
            <h3 className="text-[15px] font-semibold text-gray-800 dark:text-white">
              激活绑定
            </h3>
          </div>

          {targetPendingDevice && (
            <div className="bg-gray-50 dark:bg-gray-800/60 p-3.5 rounded-xl border border-gray-200/60 dark:border-gray-700/60 space-y-2 text-[12.5px]">
              <div className="flex items-center justify-between">
                <span className="text-gray-500 dark:text-gray-400">设备 MAC</span>
                <span className="font-medium tabular-nums text-gray-800 dark:text-gray-200">
                  {targetPendingDevice.device_id}
                </span>
              </div>
              <div className="flex items-center justify-between">
                <span className="text-gray-500 dark:text-gray-400">客户端标识</span>
                <span className="font-medium text-brand-600 dark:text-brand-400">
                  {targetPendingDevice.client_id || "-"}
                </span>
              </div>
              <div className="flex items-center justify-between">
                <span className="text-gray-500 dark:text-gray-400">配对验证码</span>
                <Badge color="warning">{targetPendingDevice.bind_code}</Badge>
              </div>
              {targetPendingDevice.last_ip && (
                <div className="flex items-center justify-between">
                  <span className="text-gray-500 dark:text-gray-400">IP 地址</span>
                  <span className="tabular-nums text-gray-700 dark:text-gray-300">
                    {targetPendingDevice.last_ip}
                  </span>
                </div>
              )}
              {targetPendingDevice.board_type && targetPendingDevice.board_type !== "Unknown" && (
                <div className="flex items-center justify-between">
                  <span className="text-gray-500 dark:text-gray-400">硬件类型</span>
                  <span className="text-gray-700 dark:text-gray-300">
                    {targetPendingDevice.board_type}
                  </span>
                </div>
              )}
            </div>
          )}

          <form onSubmit={handleRadarBindSubmit} className="space-y-4 pt-1">
            <div>
              <Label className="text-[12.5px]">设备名称</Label>
              <Input
                placeholder="例如: 会议室 S3-BOX 终端"
                value={radarName}
                onChange={(e) => setRadarName(e.target.value)}
              />
            </div>

            <div>
              <Label className="text-[12.5px]">
                智能体 <span className="text-red-500">*</span>
              </Label>
              <select
                value={radarAgentId}
                onChange={(e) => setRadarAgentId(e.target.value)}
                required
                className="w-full h-10 rounded-xl border border-gray-200 bg-white px-3 py-2 text-[13px] text-gray-800 outline-none focus:ring-2 focus:ring-brand-500/20 focus:border-brand-500 dark:border-gray-700 dark:bg-gray-900 dark:text-white cursor-pointer"
              >
                <option value="" disabled>
                  请选择智能体
                </option>
                {agents.map((ag) => (
                  <option key={ag.id} value={ag.id}>
                    {ag.name}
                  </option>
                ))}
              </select>
            </div>

            <div className="flex justify-end gap-3 pt-3">
              <Button
                variant="outline"
                type="button"
                onClick={() => setIsRadarBindModalOpen(false)}
                disabled={isSubmitting}
                className="text-[13px]"
              >
                取消
              </Button>
              <Button
                type="submit"
                disabled={isSubmitting}
                className="bg-brand-500 hover:bg-brand-600 text-white text-[13px] cursor-pointer"
              >
                {isSubmitting ? "正在保存..." : "保存"}
              </Button>
            </div>
          </form>
        </div>
      </Modal>

      {/* 拒绝设备确认弹窗 */}
      <ConfirmModal
        isOpen={!!rejectTarget}
        onClose={() => !isRejecting && setRejectTarget(null)}
        onConfirm={handleConfirmReject}
        title="确认拒绝该设备？"
        loading={isRejecting}
        loadingText="正在处理..."
        description={
          <>
            设备 <span className="font-semibold text-red-500">{rejectTarget?.device_id}</span>{" "}
            将被拒绝并标记为停用，无法再发起连接。
          </>
        }
      />
    </>
  );
}
