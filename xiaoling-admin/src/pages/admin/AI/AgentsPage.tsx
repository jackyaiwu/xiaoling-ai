import { useState, useEffect, useCallback, useMemo } from "react";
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
import TextArea from "../../../components/form/input/TextArea";
import Label from "../../../components/form/Label";
import Pagination from "../../../components/ui/pagination/Pagination";
import Badge from "../../../components/ui/badge/Badge";
import ActionBadge from "../../../components/ui/badge/ActionBadge";
import TableActionButton from "../../../components/ui/button/TableActionButton";
import SpinnerTwo from "../../../components/ui/spinner/SpinnerTwo";
import ModelTransfer, {
  normalizeModelSelections,
} from "../../../components/ui/transfer/ModelTransfer";
import McpToolTransfer from "../../../components/ui/transfer/McpToolTransfer";
import {
  aiService,
  AgentItem,
  AgentModelBindingInput,
  McpToolItem,
  ModelProviderItem,
} from "../../../services/aiService";
import {
  deviceService,
  BoundDevice,
} from "../../../services/deviceService";
import { ApiError, getErrorMessage } from "../../../services/apiClient";
import { useDebouncedValue } from "../../../hooks/useDebouncedValue";
import { useFeedback } from "../../../hooks/useFeedback";
import { SearchIcon } from "../../../icons";

/**
 * 从智能体的 models 列表提取初始关联模型列表
 */
function extractAgentInitialBindings(agent: AgentItem): AgentModelBindingInput[] {
  if (agent.models && agent.models.length > 0) {
    return agent.models.map((m) => ({
      provider_id: m.provider_id,
      is_default: Boolean(m.is_default),
    }));
  }
  return [];
}

export default function AgentsPage() {
  const [loading, setLoading] = useState(true);
  const [agents, setAgents] = useState<AgentItem[]>([]);
  const [totalAgents, setTotalAgents] = useState(0);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const [providers, setProviders] = useState<ModelProviderItem[]>([]);
  const [mcpTools, setMcpTools] = useState<McpToolItem[]>([]);
  const [allAgents, setAllAgents] = useState<AgentItem[]>([]);
  const [devices, setDevices] = useState<BoundDevice[]>([]);
  const [searchTerm, setSearchTerm] = useState("");
  const debouncedSearchTerm = useDebouncedValue(searchTerm, 300);
  const [forbidden, setForbidden] = useState(false);

  // Create / Edit Agent Modal State
  const [isModalOpen, setIsModalOpen] = useState(false);
  const [isCreating, setIsCreating] = useState(false);
  const [editingAgentId, setEditingAgentId] = useState<string | null>(null);
  const [formCode, setFormCode] = useState("");
  const [formName, setFormName] = useState("");
  const [formWelcome, setFormWelcome] = useState("");
  const [formPrompt, setFormPrompt] = useState("");
  const [formIsActive, setFormIsActive] = useState(true);
  const [isSaving, setIsSaving] = useState(false);

  // Model Transfer Modal State
  const [modelsModalAgent, setModelsModalAgent] = useState<AgentItem | null>(
    null,
  );
  const [modelsModalSelected, setModelsModalSelected] = useState<
    AgentModelBindingInput[]
  >([]);
  const [isSavingModels, setIsSavingModels] = useState(false);

  // MCP Tool Transfer Modal State
  const [toolsModalAgent, setToolsModalAgent] = useState<AgentItem | null>(
    null,
  );
  const [toolsModalSelected, setToolsModalSelected] = useState<string[]>([]);
  const [isSavingTools, setIsSavingTools] = useState(false);

  // Linked Devices Modal State
  const [devicesModalAgent, setDevicesModalAgent] = useState<AgentItem | null>(
    null,
  );
  const [deviceFilter, setDeviceFilter] = useState<"assigned" | "other" | "all">(
    "assigned",
  );
  const [deviceSearch, setDeviceSearch] = useState("");
  const [selectedDeviceIds, setSelectedDeviceIds] = useState<string[]>([]);
  const [targetReassignAgentId, setTargetReassignAgentId] = useState<string>("");
  const [isReassignSubmitting, setIsReassignSubmitting] = useState(false);

  // Whole-Agent Device Migration Modal State
  const [isTransferAllModalOpen, setIsTransferAllModalOpen] = useState(false);
  const [transferAllTargetId, setTransferAllTargetId] = useState<string>("");
  const [isTransferAllSubmitting, setIsTransferAllSubmitting] = useState(false);

  // Delete Modal State
  const [isDeleteModalOpen, setIsDeleteModalOpen] = useState(false);
  const [deletingAgent, setDeletingAgent] = useState<AgentItem | null>(null);
  const [isDeleting, setIsDeleting] = useState(false);

  const [, setFeedback] = useFeedback();

  const providerMap = useMemo(
    () => new Map(providers.map((p) => [p.id, p])),
    [providers],
  );

  const agentDeviceMap = useMemo(() => {
    const map = new Map<string, BoundDevice[]>();
    for (const d of devices) {
      const aId = d.agent_id || "";
      if (!map.has(aId)) {
        map.set(aId, []);
      }
      map.get(aId)!.push(d);
    }
    return map;
  }, [devices]);

  const fetchDevices = useCallback(async () => {
    try {
      const devRes = await deviceService.listBoundDevices(1, 200);
      setDevices(devRes.items || []);
    } catch {
      // 无设备权限时静默展示 0 台设备，不阻塞智能体主表
    }
  }, []);

  const fetchCatalogOptions = useCallback(async () => {
    try {
      const [providersRes, mcpRes, allAgentsRes] = await Promise.all([
        aiService.listProviders({ page: 1, size: 200 }),
        aiService.listMcpTools({ page: 1, size: 200 }),
        aiService.listAgents({ page: 1, size: 200 }),
      ]);
      setProviders(providersRes.items || []);
      setMcpTools(mcpRes.items || []);
      setAllAgents(allAgentsRes.items || []);
    } catch {
      // 由弹窗按需展示空态
    }
  }, []);

  const fetchData = useCallback(async () => {
    setLoading(true);
    setForbidden(false);
    try {
      const agentsRes = await aiService.listAgents({
        page,
        size: pageSize,
        search: debouncedSearchTerm,
      });
      setAgents(agentsRes.items || []);
      setTotalAgents(agentsRes.total || 0);
    } catch (err: unknown) {
      if (err instanceof ApiError && err.code === 403) {
        setForbidden(true);
      }
      setFeedback({
        variant: "error",
        title: "数据加载失败",
        message: getErrorMessage(err, "未能加载智能体列表"),
      });
    } finally {
      setLoading(false);
    }
  }, [page, pageSize, debouncedSearchTerm, setFeedback]);

  useEffect(() => {
    fetchCatalogOptions();
    fetchDevices();
  }, [fetchCatalogOptions, fetchDevices]);

  useEffect(() => {
    fetchData();
  }, [fetchData]);

  // 打开新建弹窗
  const handleOpenCreateModal = () => {
    setIsCreating(true);
    setEditingAgentId(null);
    setFormCode("");
    setFormName("");
    setFormWelcome("你好，我是小灵，有什么可以帮您？");
    setFormPrompt("");
    setFormIsActive(true);
    setFeedback(null);
    setIsModalOpen(true);
  };

  // 打开编辑弹窗
  const handleOpenEditModal = (agent: AgentItem) => {
    setIsCreating(false);
    setEditingAgentId(agent.id);
    setFormCode(agent.agent_code || "");
    setFormName(agent.name || "");
    setFormWelcome(agent.welcome_msg || "");
    setFormPrompt(agent.system_prompt || "");
    setFormIsActive(agent.is_active !== false);
    setFeedback(null);
    setIsModalOpen(true);
  };

  // 提交新建或保存编辑
  const handleSaveAgentSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (isSaving) return;
    if (!formName.trim() || !formCode.trim()) {
      setFeedback({
        variant: "error",
        title: "参数不完整",
        message: "智能体名称与智能体编码均为必填项。",
      });
      return;
    }

    setIsSaving(true);
    try {
      if (isCreating) {
        await aiService.createAgent({
          agent_code: formCode.trim(),
          name: formName.trim(),
          welcome_msg: formWelcome.trim(),
          system_prompt: formPrompt.trim(),
          is_active: formIsActive,
        });
        setFeedback({
          variant: "success",
          title: "智能体创建成功",
          message: `智能体 [${formName.trim()}] 已成功创建！`,
        });
      } else {
        if (!editingAgentId) return;
        await aiService.updateAgent(editingAgentId, {
          agent_code: formCode.trim(),
          name: formName.trim(),
          welcome_msg: formWelcome.trim(),
          system_prompt: formPrompt.trim(),
          is_active: formIsActive,
        });
        setFeedback({
          variant: "success",
          title: "智能体更新成功",
          message: `智能体 [${formName.trim()}] 的基础信息与提示词已实时生效！`,
        });
      }

      setIsModalOpen(false);
      await Promise.all([fetchData(), fetchCatalogOptions()]);
    } catch (err: unknown) {
      setFeedback({
        variant: "error",
        title: isCreating ? "创建失败" : "更新失败",
        message: getErrorMessage(err, "未能保存智能体配置"),
      });
    } finally {
      setIsSaving(false);
    }
  };

  // 打开关联模型穿梭框弹窗
  const handleOpenModelsModal = (agent: AgentItem) => {
    const initialBindings = extractAgentInitialBindings(agent);
    setModelsModalAgent(agent);
    setModelsModalSelected(
      normalizeModelSelections(initialBindings, providerMap),
    );
    setFeedback(null);
  };

  // 保存关联模型与默认配置
  const handleSaveAgentModels = async () => {
    if (!modelsModalAgent || isSavingModels) return;
    setIsSavingModels(true);
    try {
      const normalized = normalizeModelSelections(
        modelsModalSelected,
        providerMap,
      );
      await aiService.updateAgentModels(modelsModalAgent.id, normalized);
      setFeedback({
        variant: "success",
        title: "关联模型已更新",
        message: `智能体 [${modelsModalAgent.name}] 的关联模型与默认硬件槽位已同步生效！`,
      });
      setModelsModalAgent(null);
      await fetchData();
    } catch (err: unknown) {
      setFeedback({
        variant: "error",
        title: "保存失败",
        message: getErrorMessage(err, "未能更新智能体关联模型"),
      });
    } finally {
      setIsSavingModels(false);
    }
  };

  // 打开关联 MCP 工具穿梭框弹窗
  const handleOpenToolsModal = (agent: AgentItem) => {
    setToolsModalAgent(agent);
    setToolsModalSelected((agent.tools || []).map((t) => t.tool_id));
    setFeedback(null);
  };

  // 保存关联 MCP 工具
  const handleSaveAgentTools = async () => {
    if (!toolsModalAgent || isSavingTools) return;
    setIsSavingTools(true);
    try {
      await aiService.updateAgentTools(toolsModalAgent.id, toolsModalSelected);
      setFeedback({
        variant: "success",
        title: "关联 MCP 工具已更新",
        message: `智能体 [${toolsModalAgent.name}] 的外部 MCP 工具列表已同步生效！`,
      });
      setToolsModalAgent(null);
      await fetchData();
    } catch (err: unknown) {
      setFeedback({
        variant: "error",
        title: "保存失败",
        message: getErrorMessage(err, "未能更新智能体关联 MCP 工具"),
      });
    } finally {
      setIsSavingTools(false);
    }
  };

  // 打开关联设备弹窗
  const handleOpenDevicesModal = (agent: AgentItem) => {
    const assigned = agentDeviceMap.get(agent.id) || [];
    const candidateAgents = allAgents.length > 0 ? allAgents : agents;
    const otherAgent = candidateAgents.find((a) => a.id !== agent.id);
    setDevicesModalAgent(agent);
    setDeviceFilter(assigned.length > 0 ? "assigned" : "all");
    setDeviceSearch("");
    setSelectedDeviceIds([]);
    setTargetReassignAgentId(
      assigned.length > 0 ? otherAgent?.id || "" : agent.id,
    );
    setFeedback(null);
  };

  const modalAgentOptions = useMemo(
    () => (allAgents.length > 0 ? allAgents : agents),
    [allAgents, agents],
  );

  const filteredModalDevices = useMemo(() => {
    if (!devicesModalAgent) return [];
    let list: BoundDevice[] = [];
    if (deviceFilter === "assigned") {
      list = devices.filter((d) => d.agent_id === devicesModalAgent.id);
    } else if (deviceFilter === "other") {
      list = devices.filter((d) => d.agent_id !== devicesModalAgent.id);
    } else {
      list = devices;
    }
    if (!deviceSearch.trim()) return list;
    const term = deviceSearch.toLowerCase();
    return list.filter(
      (d) =>
        d.device_id.toLowerCase().includes(term) ||
        (d.name && d.name.toLowerCase().includes(term)) ||
        (d.client_id && d.client_id.toLowerCase().includes(term)),
    );
  }, [devicesModalAgent, devices, deviceFilter, deviceSearch]);

  const isAllModalDevicesSelected =
    filteredModalDevices.length > 0 &&
    filteredModalDevices.every((d) => selectedDeviceIds.includes(d.device_id));

  const handleToggleSelectDevice = (deviceId: string) => {
    setSelectedDeviceIds((prev) =>
      prev.includes(deviceId)
        ? prev.filter((id) => id !== deviceId)
        : [...prev, deviceId],
    );
  };

  const handleToggleSelectAllDevices = () => {
    if (isAllModalDevicesSelected) {
      const currentIds = new Set(filteredModalDevices.map((d) => d.device_id));
      setSelectedDeviceIds((prev) => prev.filter((id) => !currentIds.has(id)));
    } else {
      const newIds = new Set([
        ...selectedDeviceIds,
        ...filteredModalDevices.map((d) => d.device_id),
      ]);
      setSelectedDeviceIds(Array.from(newIds));
    }
  };

  // 批量划拨关联设备
  const handleBatchReassignSubmit = async () => {
    if (
      selectedDeviceIds.length === 0 ||
      !targetReassignAgentId ||
      isReassignSubmitting
    ) {
      return;
    }
    setIsReassignSubmitting(true);
    try {
      const res = await deviceService.reassignDevices(
        selectedDeviceIds,
        targetReassignAgentId,
      );
      const targetAgent = modalAgentOptions.find(
        (a) => a.id === targetReassignAgentId,
      );
      setDevicesModalAgent(null);
      setFeedback({
        variant: "success",
        title: "划拨成功",
        message: `已将 ${res.count || selectedDeviceIds.length} 台设备划拨至「${targetAgent?.name || targetReassignAgentId}」`,
      });
      await fetchDevices();
    } catch (err: unknown) {
      setFeedback({
        variant: "error",
        title: "划拨失败",
        message: getErrorMessage(err, "未能调配设备所属智能体"),
      });
    } finally {
      setIsReassignSubmitting(false);
    }
  };

  // 打开整体迁移弹窗
  const handleOpenTransferAllModal = () => {
    if (!devicesModalAgent) return;
    const other = modalAgentOptions.find((a) => a.id !== devicesModalAgent.id);
    setTransferAllTargetId(other ? other.id : "");
    setIsTransferAllModalOpen(true);
  };

  // 提交整体迁移
  const handleTransferAllSubmit = async () => {
    if (
      !devicesModalAgent ||
      !transferAllTargetId ||
      isTransferAllSubmitting
    ) {
      return;
    }
    setIsTransferAllSubmitting(true);
    try {
      const res = await deviceService.transferAgentDevices(
        devicesModalAgent.id,
        transferAllTargetId,
      );
      const targetAgent = modalAgentOptions.find(
        (a) => a.id === transferAllTargetId,
      );
      setIsTransferAllModalOpen(false);
      setDevicesModalAgent(null);
      setFeedback({
        variant: "success",
        title: "整体迁移成功",
        message: `已将「${devicesModalAgent.name}」名下的 ${res.count} 台设备迁移至「${targetAgent?.name || transferAllTargetId}」`,
      });
      await fetchDevices();
    } catch (err: unknown) {
      setFeedback({
        variant: "error",
        title: "整体迁移失败",
        message: getErrorMessage(err, "全量迁移设备失败"),
      });
    } finally {
      setIsTransferAllSubmitting(false);
    }
  };

  // 打开删除弹窗
  const handleOpenDeleteModal = (agent: AgentItem) => {
    setDeletingAgent(agent);
    setIsDeleteModalOpen(true);
  };

  // 确认删除智能体
  const handleConfirmDelete = async () => {
    if (!deletingAgent || isDeleting) return;
    setIsDeleting(true);
    try {
      await aiService.deleteAgent(deletingAgent.id);
      setIsDeleteModalOpen(false);
      setFeedback({
        variant: "success",
        title: "智能体已删除",
        message: `智能体 [${deletingAgent.name}] 已从系统中移除。`,
      });
      await Promise.all([fetchData(), fetchCatalogOptions()]);
    } catch (err: unknown) {
      setFeedback({
        variant: "error",
        title: "删除失败",
        message: getErrorMessage(err, "未能删除指定智能体"),
      });
      setIsDeleteModalOpen(false);
    } finally {
      setIsDeleting(false);
    }
  };

  return (
    <>
      <PageMeta
        title="智能体管理 | 小灵"
        description="配置硬件语音交互智能体的欢迎语、系统提示词与多模态模型映射"
      />

      <div className="space-y-6">
        <div className="rounded-2xl border border-gray-200 bg-white p-5 lg:p-6 dark:border-gray-800 dark:bg-white/[0.03]">
          {/* Header 区域：标题 + 搜索框 + 新增按钮 */}
          <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4 mb-4">
            <div>
              <h3 className="text-[15px] font-semibold text-gray-800 dark:text-white">
                智能体管理
              </h3>
            </div>

            <div className="flex items-center gap-3">
              <div className="relative">
                <SearchIcon className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-gray-400" />
                <input
                  type="text"
                  placeholder="搜索智能体名称 / 编码 / 提示词..."
                  value={searchTerm}
                  onChange={(e) => {
                    setSearchTerm(e.target.value);
                    setPage(1);
                  }}
                  className="pl-8 pr-3 py-1.5 text-[12.5px] rounded-lg border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800 text-gray-800 dark:text-gray-200 placeholder-gray-400 focus:outline-none focus:border-brand-500 w-60"
                />
              </div>
              <button
                type="button"
                onClick={handleOpenCreateModal}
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
          ) : agents.length === 0 ? (
            <div className="text-center py-10 text-[13px] text-gray-400 border border-dashed border-gray-200 dark:border-gray-800 rounded-xl">
              {forbidden
                ? "当前角色无权查看该模块数据。"
                : searchTerm
                  ? "未找到匹配的智能体。"
                  : "暂无智能体，请点击上方按钮新建。"}
            </div>
          ) : (
            <>
              <TableContainer>
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableCell isHeader>智能体名称</TableCell>
                      <TableCell isHeader>智能体编码</TableCell>
                      <TableCell isHeader>开场欢迎语</TableCell>
                      <TableCell isHeader>系统提示词</TableCell>
                      <TableCell isHeader>状态</TableCell>
                      <TableCell isHeader>关联模型</TableCell>
                      <TableCell isHeader>关联MCP</TableCell>
                      <TableCell isHeader>关联设备</TableCell>
                      <TableCell isHeader>操作</TableCell>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {agents.map((agent) => {
                      const modelCount = (agent.models || []).length;
                      const modelTooltip =
                        modelCount > 0
                          ? agent.models.map((m) => m.name).join(" / ")
                          : "点击配置关联模型";
                      const toolCount = (agent.tools || []).length;
                      const toolTooltip =
                        toolCount > 0
                          ? agent.tools.map((t) => t.name).join(" / ")
                          : "点击配置关联 MCP 工具";
                      const assignedDevices = agentDeviceMap.get(agent.id) || [];
                      const deviceCount = assignedDevices.length;
                      const deviceTooltip =
                        deviceCount > 0
                          ? assignedDevices
                              .map((d) => d.name || d.device_id)
                              .join(" / ")
                          : "点击管理关联设备";
                      const welcomeText = agent.welcome_msg || "";

                      return (
                        <TableRow key={agent.id}>
                          <TableCell className="whitespace-nowrap">
                            {agent.name}
                          </TableCell>
                          <TableCell className="whitespace-nowrap">
                            {agent.agent_code}
                          </TableCell>
                          <TableCell tone="muted" className="max-w-[200px]">
                            <p className="line-clamp-1" title={welcomeText}>
                              {welcomeText || "-"}
                            </p>
                          </TableCell>
                          <TableCell tone="muted" className="max-w-md">
                            <p className="line-clamp-2" title={agent.system_prompt || ""}>
                              {agent.system_prompt || "-"}
                            </p>
                          </TableCell>
                          <TableCell>
                            <Badge color={agent.is_active ? "success" : "light"}>
                              {agent.is_active ? "正常" : "停用"}
                            </Badge>
                          </TableCell>
                          <TableCell className="whitespace-nowrap">
                            <ActionBadge
                              active={modelCount > 0}
                              onClick={() => handleOpenModelsModal(agent)}
                              title={modelTooltip}
                            >
                              {`${modelCount} 个模型`}
                            </ActionBadge>
                          </TableCell>
                          <TableCell className="whitespace-nowrap">
                            <ActionBadge
                              active={toolCount > 0}
                              onClick={() => handleOpenToolsModal(agent)}
                              title={toolTooltip}
                            >
                              {`${toolCount} 个工具`}
                            </ActionBadge>
                          </TableCell>
                          <TableCell className="whitespace-nowrap">
                            <ActionBadge
                              active={deviceCount > 0}
                              onClick={() => handleOpenDevicesModal(agent)}
                              title={deviceTooltip}
                            >
                              {`${deviceCount} 台设备`}
                            </ActionBadge>
                          </TableCell>
                          <TableCell className="whitespace-nowrap">
                            <div className="inline-flex items-center gap-1.5">
                              <TableActionButton
                                tone="primary"
                                title="编辑智能体基础信息与提示词"
                                onClick={() => handleOpenEditModal(agent)}
                              >
                                编辑
                              </TableActionButton>
                              <TableActionButton
                                tone="danger"
                                title="删除智能体"
                                onClick={() => handleOpenDeleteModal(agent)}
                              >
                                删除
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
                total={totalAgents}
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

      {/* 新建 / 编辑智能体基础信息 Modal */}
      <Modal
        isOpen={isModalOpen}
        onClose={() => !isSaving && setIsModalOpen(false)}
        className="max-w-2xl p-6"
      >
        <div className="space-y-4">
          <div className="border-b border-gray-100 dark:border-gray-800 pb-3">
            <h3 className="text-[15px] font-semibold text-gray-800 dark:text-white">
              {isCreating ? "新增智能体" : "编辑智能体"}
            </h3>
          </div>

          <form onSubmit={handleSaveAgentSubmit} className="space-y-4 pt-1">
            <div className="space-y-3.5 max-h-[65vh] overflow-y-auto pr-1.5">
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <Label>
                    智能体名称 <span className="text-red-500">*</span>
                  </Label>
                  <Input
                    type="text"
                    value={formName}
                    onChange={(e) => setFormName(e.target.value)}
                    placeholder="例如: 小灵全栈语音助手"
                    required
                  />
                </div>

                <div>
                  <Label>
                    智能体编码 <span className="text-red-500">*</span>
                  </Label>
                  <Input
                    type="text"
                    value={formCode}
                    onChange={(e) => setFormCode(e.target.value)}
                    placeholder="例如: default-local 或 realtime-s2s"
                    className="font-mono"
                    required
                  />
                </div>
              </div>

              <div>
                <Label>状态</Label>
                <div className="flex items-center gap-6 pt-1">
                  <label className="inline-flex items-center gap-2 cursor-pointer">
                    <input
                      type="radio"
                      name="agent_form_is_active"
                      checked={formIsActive === true}
                      onChange={() => setFormIsActive(true)}
                      className="w-4 h-4 text-brand-500 focus:ring-brand-500 cursor-pointer"
                    />
                    <span className="text-[13px] font-medium text-gray-700 dark:text-gray-300">
                      正常
                    </span>
                  </label>
                  <label className="inline-flex items-center gap-2 cursor-pointer">
                    <input
                      type="radio"
                      name="agent_form_is_active"
                      checked={formIsActive === false}
                      onChange={() => setFormIsActive(false)}
                      className="w-4 h-4 text-brand-500 focus:ring-brand-500 cursor-pointer"
                    />
                    <span className="text-[13px] font-medium text-gray-700 dark:text-gray-300">
                      停用
                    </span>
                  </label>
                </div>
              </div>

              <div>
                <Label>开场欢迎语</Label>
                <Input
                  type="text"
                  value={formWelcome}
                  onChange={(e) => setFormWelcome(e.target.value)}
                  placeholder="唤醒后首句播报欢迎语，例如: 主人我在呢，随时为您服务"
                />
              </div>

              <div>
                <Label>系统提示词</Label>
                <TextArea
                  rows={7}
                  value={formPrompt}
                  onChange={(val) => setFormPrompt(val)}
                  placeholder="请输入智能体人设、回复风格与工具调用指令..."
                />
              </div>
            </div>

            <div className="flex justify-end gap-3 pt-3 border-t border-gray-100 dark:border-gray-800">
              <Button
                variant="outline"
                type="button"
                onClick={() => setIsModalOpen(false)}
                disabled={isSaving}
                className="text-[13px]"
              >
                取消
              </Button>
              <Button
                type="submit"
                disabled={isSaving}
                className="bg-brand-500 hover:bg-brand-600 text-white text-[13px]"
              >
                {isSaving ? "正在保存..." : "保存"}
              </Button>
            </div>
          </form>
        </div>
      </Modal>

      {/* 关联模型穿梭框 Modal */}
      <Modal
        isOpen={Boolean(modelsModalAgent)}
        onClose={() => !isSavingModels && setModelsModalAgent(null)}
        className="max-w-4xl p-6"
      >
        <div className="space-y-4">
          <div className="flex items-center gap-2.5 flex-wrap">
            <h3 className="text-[16px] font-semibold text-gray-800 dark:text-white">
              {modelsModalAgent?.name}
            </h3>
            {modelsModalAgent && (
              <Badge color={modelsModalAgent.is_active ? "success" : "light"}>
                {modelsModalAgent.is_active ? "正常" : "停用"}
              </Badge>
            )}
          </div>

          <div>
            <Label className="mb-2">关联模型</Label>
            <ModelTransfer
              allProviders={providers}
              selectedModels={modelsModalSelected}
              onChange={setModelsModalSelected}
            />
          </div>

          <div className="flex justify-end gap-3 pt-2 border-t border-gray-100 dark:border-gray-800">
            <Button
              variant="outline"
              type="button"
              onClick={() => setModelsModalAgent(null)}
              disabled={isSavingModels}
              className="text-[13px]"
            >
              取消
            </Button>
            <Button
              type="button"
              onClick={handleSaveAgentModels}
              disabled={isSavingModels}
              className="bg-brand-500 hover:bg-brand-600 text-white text-[13px]"
            >
              {isSavingModels ? "正在保存..." : "保存"}
            </Button>
          </div>
        </div>
      </Modal>

      {/* 关联 MCP 工具穿梭框 Modal */}
      <Modal
        isOpen={Boolean(toolsModalAgent)}
        onClose={() => !isSavingTools && setToolsModalAgent(null)}
        className="max-w-4xl p-6"
      >
        <div className="space-y-4">
          <div className="flex items-center gap-2.5 flex-wrap">
            <h3 className="text-[16px] font-semibold text-gray-800 dark:text-white">
              {toolsModalAgent?.name}
            </h3>
            {toolsModalAgent && (
              <Badge color={toolsModalAgent.is_active ? "success" : "light"}>
                {toolsModalAgent.is_active ? "正常" : "停用"}
              </Badge>
            )}
          </div>

          <div>
            <Label className="mb-2">关联 MCP 工具</Label>
            <McpToolTransfer
              allTools={mcpTools}
              selectedToolIds={toolsModalSelected}
              onChange={setToolsModalSelected}
            />
          </div>

          <div className="flex justify-end gap-3 pt-2 border-t border-gray-100 dark:border-gray-800">
            <Button
              variant="outline"
              type="button"
              onClick={() => setToolsModalAgent(null)}
              disabled={isSavingTools}
              className="text-[13px]"
            >
              取消
            </Button>
            <Button
              type="button"
              onClick={handleSaveAgentTools}
              disabled={isSavingTools}
              className="bg-brand-500 hover:bg-brand-600 text-white text-[13px]"
            >
              {isSavingTools ? "正在保存..." : "保存"}
            </Button>
          </div>
        </div>
      </Modal>

      {/* 关联设备管理 Modal */}
      <Modal
        isOpen={Boolean(devicesModalAgent)}
        onClose={() => !isReassignSubmitting && setDevicesModalAgent(null)}
        className="max-w-4xl p-6"
      >
        <div className="space-y-4">
          <div className="flex items-center justify-between gap-3 flex-wrap">
            <div className="flex items-center gap-2.5 flex-wrap">
              <h3 className="text-[16px] font-semibold text-gray-800 dark:text-white">
                {devicesModalAgent?.name}
              </h3>
              {devicesModalAgent?.agent_code && (
                <span className="font-mono text-[13px] text-brand-600 dark:text-brand-400">
                  [{devicesModalAgent.agent_code}]
                </span>
              )}
              {devicesModalAgent && (
                <Badge color={devicesModalAgent.is_active ? "success" : "light"}>
                  {devicesModalAgent.is_active ? "正常" : "停用"}
                </Badge>
              )}
            </div>

            {devicesModalAgent &&
              (agentDeviceMap.get(devicesModalAgent.id) || []).length > 0 &&
              modalAgentOptions.length > 1 && (
                <button
                  type="button"
                  onClick={handleOpenTransferAllModal}
                  className="px-3 py-1.5 rounded-lg border border-brand-200 dark:border-brand-800 bg-brand-50/50 dark:bg-brand-950/30 hover:bg-brand-50 dark:hover:bg-brand-950/50 text-brand-600 dark:text-brand-400 text-[12.5px] font-medium transition cursor-pointer"
                >
                  整体迁移
                </button>
              )}
          </div>

          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
            <div className="flex items-center gap-1 p-1 bg-gray-100/80 dark:bg-gray-800/80 rounded-lg text-[12.5px]">
              <button
                type="button"
                onClick={() => setDeviceFilter("assigned")}
                className={`px-3 py-1 rounded-md font-medium transition-all cursor-pointer ${
                  deviceFilter === "assigned"
                    ? "bg-white text-gray-800 shadow-xs dark:bg-gray-700 dark:text-white"
                    : "text-gray-500 hover:text-gray-800 dark:text-gray-400 dark:hover:text-white"
                }`}
              >
                当前智能体
              </button>
              <button
                type="button"
                onClick={() => setDeviceFilter("other")}
                className={`px-3 py-1 rounded-md font-medium transition-all cursor-pointer ${
                  deviceFilter === "other"
                    ? "bg-white text-gray-800 shadow-xs dark:bg-gray-700 dark:text-white"
                    : "text-gray-500 hover:text-gray-800 dark:text-gray-400 dark:hover:text-white"
                }`}
              >
                其他智能体
              </button>
              <button
                type="button"
                onClick={() => setDeviceFilter("all")}
                className={`px-3 py-1 rounded-md font-medium transition-all cursor-pointer ${
                  deviceFilter === "all"
                    ? "bg-white text-gray-800 shadow-xs dark:bg-gray-700 dark:text-white"
                    : "text-gray-500 hover:text-gray-800 dark:text-gray-400 dark:hover:text-white"
                }`}
              >
                全部
              </button>
            </div>

            <div className="relative w-full sm:w-64">
              <span className="absolute inset-y-0 left-0 flex items-center pl-2.5 pointer-events-none text-gray-400">
                <SearchIcon className="w-3.5 h-3.5" />
              </span>
              <input
                type="text"
                placeholder="搜索名称、MAC 或客户端..."
                value={deviceSearch}
                onChange={(e) => setDeviceSearch(e.target.value)}
                className="w-full pl-8 pr-3 py-1.5 text-[12.5px] rounded-lg border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800 text-gray-800 dark:text-gray-200 placeholder-gray-400 focus:outline-none focus:border-brand-500"
              />
            </div>
          </div>

          <div className="max-h-[360px] overflow-y-auto rounded-xl border border-gray-200 dark:border-gray-800">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableCell isHeader className="w-10">
                    <input
                      type="checkbox"
                      checked={isAllModalDevicesSelected}
                      onChange={handleToggleSelectAllDevices}
                      className="rounded border-gray-300 text-brand-500 focus:ring-brand-500 cursor-pointer"
                    />
                  </TableCell>
                  <TableCell isHeader>设备名称</TableCell>
                  <TableCell isHeader>设备 MAC</TableCell>
                  <TableCell isHeader>客户端标识</TableCell>
                  <TableCell isHeader>当前智能体</TableCell>
                  <TableCell isHeader>状态</TableCell>
                </TableRow>
              </TableHeader>
              <TableBody>
                {filteredModalDevices.length === 0 ? (
                  <TableRow>
                    <TableCell
                      colSpan={6}
                      className="text-center py-8 text-gray-400 text-[13px]"
                    >
                      暂无匹配的设备
                    </TableCell>
                  </TableRow>
                ) : (
                  filteredModalDevices.map((d) => {
                    const isChecked = selectedDeviceIds.includes(d.device_id);
                    return (
                      <TableRow
                        key={d.device_id}
                        className={`cursor-pointer transition-colors ${
                          isChecked ? "bg-brand-50/40 dark:bg-brand-950/20" : ""
                        }`}
                        onClick={() => handleToggleSelectDevice(d.device_id)}
                      >
                        <TableCell>
                          <input
                            type="checkbox"
                            checked={isChecked}
                            onChange={() => handleToggleSelectDevice(d.device_id)}
                            onClick={(e: React.MouseEvent) => e.stopPropagation()}
                            className="rounded border-gray-300 text-brand-500 focus:ring-brand-500 cursor-pointer"
                          />
                        </TableCell>
                        <TableCell className="max-w-[160px]">
                          <span className="block truncate" title={d.name}>
                            {d.name || "-"}
                          </span>
                        </TableCell>
                        <TableCell tabular className="whitespace-nowrap">
                          <div className="flex items-center gap-2">
                            <span
                              className={`w-2 h-2 rounded-full shrink-0 ${
                                d.is_online
                                  ? "bg-emerald-500 animate-pulse"
                                  : "bg-gray-300 dark:bg-gray-600"
                              }`}
                              title={d.is_online ? "当前在线" : "离线"}
                            />
                            <span>{d.device_id}</span>
                          </div>
                        </TableCell>
                        <TableCell tone="muted">{d.client_id || "-"}</TableCell>
                        <TableCell>
                          {d.agent_name ||
                            modalAgentOptions.find((a) => a.id === d.agent_id)
                              ?.name ||
                            "默认智能体"}
                        </TableCell>
                        <TableCell>
                          <Badge color={d.is_active !== false ? "success" : "light"}>
                            {d.is_active !== false ? "正常" : "停用"}
                          </Badge>
                        </TableCell>
                      </TableRow>
                    );
                  })
                )}
              </TableBody>
            </Table>
          </div>

          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 pt-3 border-t border-gray-100 dark:border-gray-800">
            <div className="text-[13px] text-gray-600 dark:text-gray-300 tabular-nums">
              已选{" "}
              <span className="font-semibold text-brand-600 dark:text-brand-400">
                {selectedDeviceIds.length}
              </span>{" "}
              台
            </div>

            <div className="flex flex-wrap items-center gap-3">
              <div className="flex items-center gap-2">
                <span className="text-[12.5px] text-gray-500 whitespace-nowrap">
                  划拨至
                </span>
                <select
                  value={targetReassignAgentId}
                  onChange={(e) => setTargetReassignAgentId(e.target.value)}
                  className="py-1.5 rounded-lg border border-gray-300 bg-white px-3 text-[12.5px] text-gray-800 outline-none focus:border-brand-500 dark:border-gray-700 dark:bg-gray-900 dark:text-white cursor-pointer min-w-[170px]"
                >
                  <option value="" disabled>
                    请选择目标智能体
                  </option>
                  {modalAgentOptions.map((ag) => (
                    <option key={ag.id} value={ag.id}>
                      {ag.name} ({ag.agent_code})
                    </option>
                  ))}
                </select>
              </div>

              <div className="flex items-center gap-2">
                <Button
                  variant="outline"
                  type="button"
                  onClick={() => setDevicesModalAgent(null)}
                  disabled={isReassignSubmitting}
                  className="text-[13px]"
                >
                  取消
                </Button>
                <Button
                  type="button"
                  disabled={
                    selectedDeviceIds.length === 0 ||
                    !targetReassignAgentId ||
                    isReassignSubmitting
                  }
                  onClick={handleBatchReassignSubmit}
                  className="bg-brand-500 hover:bg-brand-600 text-white text-[13px] cursor-pointer"
                >
                  {isReassignSubmitting ? "正在保存..." : "保存"}
                </Button>
              </div>
            </div>
          </div>
        </div>
      </Modal>

      {/* 整体迁移设备 Modal */}
      <Modal
        isOpen={isTransferAllModalOpen}
        onClose={() => !isTransferAllSubmitting && setIsTransferAllModalOpen(false)}
        className="max-w-md p-6"
      >
        <div className="space-y-4">
          <div className="border-b border-gray-100 dark:border-gray-800 pb-3">
            <h3 className="text-[15px] font-semibold text-gray-800 dark:text-white">
              整体迁移
            </h3>
          </div>

          {devicesModalAgent && (
            <div className="bg-gray-50 dark:bg-gray-800/60 p-3.5 rounded-xl border border-gray-200/60 dark:border-gray-700/60 space-y-2 text-[12.5px]">
              <div className="flex items-center justify-between">
                <span className="text-gray-500 dark:text-gray-400">原智能体</span>
                <span className="font-medium text-gray-800 dark:text-gray-200">
                  {devicesModalAgent.name} ({devicesModalAgent.agent_code})
                </span>
              </div>
              <div className="flex items-center justify-between">
                <span className="text-gray-500 dark:text-gray-400">待迁移设备</span>
                <span className="font-semibold tabular-nums text-brand-600 dark:text-brand-400">
                  {(agentDeviceMap.get(devicesModalAgent.id) || []).length} 台
                </span>
              </div>
            </div>
          )}

          <div className="space-y-4 pt-1">
            <div>
              <Label className="text-[12.5px]">
                目标智能体 <span className="text-red-500">*</span>
              </Label>
              <select
                value={transferAllTargetId}
                onChange={(e) => setTransferAllTargetId(e.target.value)}
                required
                className="w-full h-10 rounded-xl border border-gray-200 bg-white px-3 py-2 text-[13px] text-gray-800 outline-none focus:ring-2 focus:ring-brand-500/20 focus:border-brand-500 dark:border-gray-700 dark:bg-gray-900 dark:text-white cursor-pointer"
              >
                <option value="" disabled>
                  请选择目标智能体
                </option>
                {modalAgentOptions
                  .filter((ag) => ag.id !== devicesModalAgent?.id)
                  .map((ag) => (
                    <option key={ag.id} value={ag.id}>
                      {ag.name} ({ag.agent_code})
                    </option>
                  ))}
              </select>
            </div>

            <div className="flex justify-end gap-3 pt-3">
              <Button
                variant="outline"
                type="button"
                onClick={() => setIsTransferAllModalOpen(false)}
                disabled={isTransferAllSubmitting}
                className="text-[13px]"
              >
                取消
              </Button>
              <Button
                type="button"
                disabled={!transferAllTargetId || isTransferAllSubmitting}
                onClick={handleTransferAllSubmit}
                className="bg-brand-500 hover:bg-brand-600 text-white text-[13px] cursor-pointer"
              >
                {isTransferAllSubmitting ? "正在迁移..." : "确认"}
              </Button>
            </div>
          </div>
        </div>
      </Modal>

      {/* 删除确认 Modal */}
      <ConfirmModal
        isOpen={isDeleteModalOpen}
        onClose={() => setIsDeleteModalOpen(false)}
        onConfirm={handleConfirmDelete}
        title="确认删除智能体？"
        loading={isDeleting}
        loadingText="正在删除..."
        description={
          <>
            您即将删除智能体{" "}
            <span className="font-semibold text-red-500">
              {deletingAgent?.name}
            </span>
            。若该智能体已绑定硬件设备、被设为系统默认智能体或存在活跃语音会话，系统将拦截删除。
          </>
        }
      />
    </>
  );
}
