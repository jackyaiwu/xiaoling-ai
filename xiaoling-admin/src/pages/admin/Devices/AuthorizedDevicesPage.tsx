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
  BoundDevice,
} from "../../../services/deviceService";
import {
  aiService,
  AgentItem,
  pickActiveAgents,
  pickDefaultAgentId,
} from "../../../services/aiService";
import { dictService, DictItem } from "../../../services/dictService";
import { ApiError, getErrorMessage } from "../../../services/apiClient";
import { useDebouncedValue } from "../../../hooks/useDebouncedValue";
import { useFeedback } from "../../../hooks/useFeedback";
import { useDeviceActions } from "../../../hooks/useDeviceActions";
import { SearchIcon } from "../../../icons";
import { formatDateTime } from "../../../utils/date";

export default function AuthorizedDevicesPage() {
  const [loading, setLoading] = useState(true);
  const [boundDevices, setBoundDevices] = useState<BoundDevice[]>([]);
  const [totalDevices, setTotalDevices] = useState(0);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const [agents, setAgents] = useState<AgentItem[]>([]);
  const [clientDicts, setClientDicts] = useState<DictItem[]>([]);
  const [requireBind, setRequireBind] = useState(true);
  const [searchTerm, setSearchTerm] = useState("");
  const debouncedSearchTerm = useDebouncedValue(searchTerm, 300);
  const [forbidden, setForbidden] = useState(false);

  // 新增已授权设备弹窗
  const [isManualAddModalOpen, setIsManualAddModalOpen] = useState(false);
  const [manualName, setManualName] = useState("");
  const [manualDeviceId, setManualDeviceId] = useState("");
  const [manualClientId, setManualClientId] = useState<string>("Public");
  const [manualAgentId, setManualAgentId] = useState<string>("");

  // 编辑已授权设备弹窗
  const [editingDevice, setEditingDevice] = useState<BoundDevice | null>(null);
  const [isEditModalOpen, setIsEditModalOpen] = useState(false);
  const [editName, setEditName] = useState("");
  const [editAgentId, setEditAgentId] = useState<string>("");
  const [editIsActive, setEditIsActive] = useState<boolean>(true);

  const [isSubmitting, setIsSubmitting] = useState(false);
  const [, setFeedback] = useFeedback();

  const fetchDevices = useCallback(async () => {
    setForbidden(false);
    try {
      const [res, agentsRes, dictRes] = await Promise.all([
        deviceService.listBoundDevices(page, pageSize, debouncedSearchTerm),
        aiService.listAgents({ page: 1, size: 200 }),
        dictService.listDictItems({
          type: "device_client_id",
          activeOnly: true,
          page: 1,
          size: 200,
        }),
      ]);
      setBoundDevices(res.items || []);
      setTotalDevices(res.total || 0);
      setRequireBind(res.require_bind ?? true);
      setAgents(pickActiveAgents(agentsRes.items || []));
      setClientDicts(dictRes.items || []);
    } catch (err: unknown) {
      if (err instanceof ApiError && err.code === 403) {
        setForbidden(true);
      }
      setFeedback({
        variant: "error",
        title: "获取设备列表失败",
        message: getErrorMessage(err, "请求失败"),
      });
    } finally {
      setLoading(false);
    }
  }, [page, pageSize, debouncedSearchTerm, setFeedback]);

  const {
    deviceToUnbind,
    setDeviceToUnbind,
    handleUnbind,
    confirmUnbind,
    handleToggleActive,
  } = useDeviceActions({
    agents,
    onRefresh: fetchDevices,
    setFeedback,
  });

  useEffect(() => {
    fetchDevices();
  }, [fetchDevices]);

  const handleOpenManualAdd = () => {
    setManualName("");
    setManualDeviceId("");
    setManualAgentId(pickDefaultAgentId(agents));
    setManualClientId(clientDicts.length > 0 ? clientDicts[0].item_code : "Public");
    setIsManualAddModalOpen(true);
  };

  const handleManualAddSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (isSubmitting) return;
    if (!manualDeviceId.trim()) {
      setFeedback({
        variant: "error",
        title: "参数校验失败",
        message: "请填写设备 MAC",
      });
      return;
    }
    if (!manualAgentId) {
      setFeedback({
        variant: "error",
        title: "参数校验失败",
        message: "请选择智能体",
      });
      return;
    }

    setIsSubmitting(true);
    try {
      await deviceService.bindDevice({
        device_id: manualDeviceId.trim(),
        client_id: manualClientId,
        name: manualName.trim(),
        agent_id: manualAgentId,
      });
      setIsManualAddModalOpen(false);
      setFeedback({
        variant: "success",
        title: "新增设备成功",
        message: `设备 ${manualDeviceId.trim()} 已添加并授权生效`,
      });
      fetchDevices();
    } catch (err: unknown) {
      setFeedback({
        variant: "error",
        title: "新增设备失败",
        message: getErrorMessage(err, "未能添加设备，请确认 MAC 是否合法"),
      });
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleOpenEditModal = (d: BoundDevice) => {
    setEditingDevice(d);
    setEditName(d.name || "");
    setEditAgentId(d.agent_id || pickDefaultAgentId(agents));
    setEditIsActive(d.is_active !== false);
    setIsEditModalOpen(true);
  };

  const handleEditSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!editingDevice || isSubmitting) return;
    if (!editAgentId) {
      setFeedback({
        variant: "error",
        title: "参数校验失败",
        message: "请选择智能体",
      });
      return;
    }
    setIsSubmitting(true);
    try {
      await deviceService.bindDevice({
        device_id: editingDevice.device_id,
        client_id: editingDevice.client_id,
        name: editName.trim(),
        agent_id: editAgentId,
        is_active: editIsActive,
      });
      setIsEditModalOpen(false);
      setFeedback({
        variant: "success",
        title: "设备配置已更新",
        message: `设备 ${editingDevice.device_id} 配置已生效`,
      });
      fetchDevices();
    } catch (err: unknown) {
      setFeedback({
        variant: "error",
        title: "更新失败",
        message: getErrorMessage(err, "未能更新设备配置"),
      });
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <>
      <PageMeta title="设备管理 | 小灵" description="已授权硬件终端列表与配置治理" />

      <div className="space-y-5">
        <div className="rounded-2xl border border-gray-200 bg-white p-5 lg:p-6 dark:border-gray-800 dark:bg-white/[0.03]">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 mb-4">
            <div className="flex items-center gap-2.5">
              <h3 className="text-[15px] font-semibold text-gray-800 dark:text-white">
                设备管理
              </h3>
              <Badge size="sm" color={requireBind ? "primary" : "light"}>
                {requireBind ? "强制绑定" : "免密模式"}
              </Badge>
            </div>

            <div className="flex items-center gap-3">
              <div className="relative w-48 sm:w-60">
                <span className="absolute inset-y-0 left-0 flex items-center pl-2.5 pointer-events-none text-gray-400">
                  <SearchIcon className="w-3.5 h-3.5" />
                </span>
                <input
                  type="text"
                  placeholder="搜索名称、MAC 或智能体..."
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
                onClick={handleOpenManualAdd}
                className="px-3.5 py-1.5 rounded-lg bg-brand-500 hover:bg-brand-600 text-white text-[12.5px] font-medium transition shrink-0 cursor-pointer shadow-xs"
              >
                + 新增
              </button>
            </div>
          </div>

          {loading ? (
            <div className="flex justify-center py-8">
              <SpinnerTwo />
            </div>
          ) : boundDevices.length === 0 ? (
            <div className="text-center py-10 text-[13px] text-gray-400 border border-dashed border-gray-200 dark:border-gray-800 rounded-xl">
              {forbidden
                ? "当前角色无权查看该模块数据"
                : searchTerm
                  ? "未找到匹配的设备"
                  : "暂无已绑定设备"}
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
                      <TableCell isHeader>硬件类型</TableCell>
                      <TableCell isHeader>智能体</TableCell>
                      <TableCell isHeader>最后在线 IP</TableCell>
                      <TableCell isHeader>最后在线时间</TableCell>
                      <TableCell isHeader>状态</TableCell>
                      <TableCell isHeader>操作</TableCell>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {boundDevices.map((d) => {
                      const active = d.is_active !== false;
                      return (
                        <TableRow key={d.device_id}>
                          <TableCell className="max-w-[160px]">
                            <span className="block truncate" title={d.name}>
                              {d.name || "-"}
                            </span>
                          </TableCell>
                          <TableCell tabular className="whitespace-nowrap">
                            <div className="flex items-center gap-2">
                              <span
                                className={`w-2 h-2 rounded-full shrink-0 ${
                                  d.is_online ? "bg-emerald-500 animate-pulse" : "bg-gray-300 dark:bg-gray-600"
                                }`}
                                title={d.is_online ? "当前在线" : "离线"}
                              />
                              <span>{d.device_id}</span>
                            </div>
                          </TableCell>
                          <TableCell className="max-w-[160px]">
                            <span className="block truncate" title={d.client_id}>
                              {d.client_id || "-"}
                            </span>
                          </TableCell>
                          <TableCell tone="muted">
                            {d.board_type || "-"}
                          </TableCell>
                          <TableCell className="whitespace-nowrap">
                            {d.agent_name || d.agent_code || "默认智能体"}
                          </TableCell>
                          <TableCell tone="muted" tabular className="whitespace-nowrap">
                            {d.last_ip || "内网直连"}
                          </TableCell>
                          <TableCell tone="muted" tabular className="whitespace-nowrap">
                            {d.last_active_at ? formatDateTime(d.last_active_at) : (d.is_online ? "当前在线" : "-")}
                          </TableCell>
                          <TableCell>
                            <Badge color={active ? "success" : "light"}>
                              {active ? "正常" : "停用"}
                            </Badge>
                          </TableCell>
                          <TableCell className="whitespace-nowrap">
                            <div className="inline-flex items-center gap-1.5">
                              <TableActionButton
                                tone="primary"
                                title="编辑设备配置"
                                onClick={() => handleOpenEditModal(d)}
                              >
                                编辑
                              </TableActionButton>
                              <TableActionButton
                                tone={active ? "warning" : "success"}
                                title={active ? "停用设备" : "启用设备"}
                                onClick={() => handleToggleActive(d)}
                              >
                                {active ? "停用" : "启用"}
                              </TableActionButton>
                              <TableActionButton
                                tone="danger"
                                title="解绑设备"
                                onClick={() => handleUnbind(d.device_id)}
                              >
                                解绑
                              </TableActionButton>
                            </div>
                          </TableCell>
                        </TableRow>
                      );
                    })}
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

      {/* 新增设备弹窗 */}
      <Modal
        isOpen={isManualAddModalOpen}
        onClose={() => !isSubmitting && setIsManualAddModalOpen(false)}
        className="max-w-md p-6"
      >
        <div className="space-y-4">
          <div className="border-b border-gray-100 dark:border-gray-800 pb-3">
            <h3 className="text-[15px] font-semibold text-gray-800 dark:text-white">
              新增设备
            </h3>
          </div>

          <form onSubmit={handleManualAddSubmit} className="space-y-4 pt-1">
            <div>
              <Label className="text-[12.5px]">设备名称</Label>
              <Input
                placeholder="例如: 会议室 S3-BOX 终端"
                value={manualName}
                onChange={(e) => setManualName(e.target.value)}
              />
            </div>

            <div>
              <Label className="text-[12.5px]">
                设备 MAC <span className="text-red-500">*</span>
              </Label>
              <Input
                placeholder="例如: 30:ae:a4:ff:ee:01 或 ESP32_BOX_01"
                value={manualDeviceId}
                onChange={(e) => setManualDeviceId(e.target.value)}
                required
                className="text-[13px]"
              />
            </div>

            <div>
              <Label className="text-[12.5px]">
                客户端标识 <span className="text-red-500">*</span>
              </Label>
              <select
                value={manualClientId}
                onChange={(e) => setManualClientId(e.target.value)}
                required
                className="w-full h-10 rounded-xl border border-gray-200 bg-white px-3 py-2 text-[13px] text-gray-800 outline-none focus:ring-2 focus:ring-brand-500/20 focus:border-brand-500 dark:border-gray-700 dark:bg-gray-900 dark:text-white cursor-pointer"
              >
                {clientDicts.map((c) => (
                  <option key={c.id} value={c.item_code}>
                    {c.item_code}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <Label className="text-[12.5px]">
                智能体 <span className="text-red-500">*</span>
              </Label>
              <select
                value={manualAgentId}
                onChange={(e) => setManualAgentId(e.target.value)}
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
                onClick={() => setIsManualAddModalOpen(false)}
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

      {/* 编辑设备弹窗 */}
      <Modal
        isOpen={isEditModalOpen}
        onClose={() => !isSubmitting && setIsEditModalOpen(false)}
        className="max-w-md p-6"
      >
        <div className="space-y-4">
          <div className="border-b border-gray-100 dark:border-gray-800 pb-3">
            <h3 className="text-[15px] font-semibold text-gray-800 dark:text-white">
              编辑设备
            </h3>
          </div>

          <form onSubmit={handleEditSubmit} className="space-y-4 pt-1">
            <div>
              <Label className="text-[12.5px]">设备名称</Label>
              <Input
                placeholder="例如: 会议室 S3-BOX 终端"
                value={editName}
                onChange={(e) => setEditName(e.target.value)}
              />
            </div>

            <div>
              <Label className="text-[12.5px]">设备 MAC</Label>
              <Input
                value={editingDevice?.device_id || ""}
                disabled
                className="bg-gray-50 text-gray-500 dark:bg-gray-800 text-[13px]"
              />
            </div>

            <div>
              <Label className="text-[12.5px]">客户端标识</Label>
              <Input
                value={editingDevice?.client_id || "-"}
                disabled
                className="bg-gray-50 text-gray-500 dark:bg-gray-800 text-[13px]"
              />
            </div>

            <div>
              <Label className="text-[12.5px]">硬件类型</Label>
              <Input
                value={editingDevice?.board_type || "-"}
                disabled
                className="bg-gray-50 text-gray-500 dark:bg-gray-800 text-[13px]"
              />
            </div>

            <div>
              <Label className="text-[12.5px]">
                智能体 <span className="text-red-500">*</span>
              </Label>
              <select
                value={editAgentId}
                onChange={(e) => setEditAgentId(e.target.value)}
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

            <div>
              <Label className="text-[12.5px]">状态</Label>
              <div className="flex items-center gap-5 mt-1.5">
                <label className="flex items-center gap-2 cursor-pointer text-[13px] text-gray-700 dark:text-gray-300">
                  <input
                    type="radio"
                    name="editIsActive"
                    checked={editIsActive}
                    onChange={() => setEditIsActive(true)}
                    className="text-brand-500 focus:ring-brand-500 cursor-pointer"
                  />
                  <span>正常</span>
                </label>
                <label className="flex items-center gap-2 cursor-pointer text-[13px] text-gray-700 dark:text-gray-300">
                  <input
                    type="radio"
                    name="editIsActive"
                    checked={!editIsActive}
                    onChange={() => setEditIsActive(false)}
                    className="text-brand-500 focus:ring-brand-500 cursor-pointer"
                  />
                  <span>停用</span>
                </label>
              </div>
            </div>

            <div className="flex justify-end gap-3 pt-3">
              <Button
                variant="outline"
                type="button"
                onClick={() => setIsEditModalOpen(false)}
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

      <ConfirmModal
        isOpen={!!deviceToUnbind}
        onClose={() => setDeviceToUnbind(null)}
        onConfirm={confirmUnbind}
        title="确认解绑并删除设备？"
        description={
          <>
            确定要解绑设备{" "}
            <span className="font-semibold text-red-500">{deviceToUnbind}</span>{" "}
            吗？解绑后将彻底删除该设备记录及其所有历史会话与推送通知记录，此操作不可恢复。
          </>
        }
      />
    </>
  );
}
