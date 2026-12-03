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
import ActionBadge from "../../../components/ui/badge/ActionBadge";
import TableActionButton from "../../../components/ui/button/TableActionButton";
import Button from "../../../components/ui/button/Button";
import { Modal, ConfirmModal } from "../../../components/ui/modal";
import Input from "../../../components/form/input/InputField";
import Label from "../../../components/form/Label";
import Pagination from "../../../components/ui/pagination/Pagination";
import SpinnerTwo from "../../../components/ui/spinner/SpinnerTwo";
import AgentTransfer from "../../../components/ui/transfer/AgentTransfer";
import {
  aiService,
  AgentItem,
  ModelProviderItem,
} from "../../../services/aiService";
import { dictService, DictItem } from "../../../services/dictService";
import { ApiError, getErrorMessage } from "../../../services/apiClient";
import { useFeedback } from "../../../hooks/useFeedback";

const PROTOCOL_REQUIRED_TYPES = new Set(["llm", "vlm"]);

export default function ProvidersPage() {
  const [loading, setLoading] = useState(true);
  const [providers, setProviders] = useState<ModelProviderItem[]>([]);
  const [totalProviders, setTotalProviders] = useState(0);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const [selectedTypeId, setSelectedTypeId] = useState("");
  const [typeItems, setTypeItems] = useState<DictItem[]>([]);
  const [brandItems, setBrandItems] = useState<DictItem[]>([]);
  const [protocolItems, setProtocolItems] = useState<DictItem[]>([]);

  // 新增 / 编辑 Modal 状态
  const [isModalOpen, setIsModalOpen] = useState(false);
  const [isCreating, setIsCreating] = useState(false);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [formIsLocal, setFormIsLocal] = useState(false);
  const [formName, setFormName] = useState("");
  const [formBrandId, setFormBrandId] = useState("");
  const [formModelTypeId, setFormModelTypeId] = useState("");
  const [formProtocolId, setFormProtocolId] = useState("");
  const [formModelName, setFormModelName] = useState("");
  const [formApiUrl, setFormApiUrl] = useState("");
  const [formApiKey, setFormApiKey] = useState("");
  const [hasExistingKey, setHasExistingKey] = useState(false);
  const [formIsActive, setFormIsActive] = useState(true);
  const [formConfigJson, setFormConfigJson] = useState("");
  const [isSaving, setIsSaving] = useState(false);
  const [isTesting, setIsTesting] = useState(false);

  // 关联智能体穿梭框 Modal 状态
  const [agents, setAgents] = useState<AgentItem[]>([]);
  const [agentsModalProvider, setAgentsModalProvider] =
    useState<ModelProviderItem | null>(null);
  const [agentsModalSelected, setAgentsModalSelected] = useState<string[]>([]);
  const [isSavingAgents, setIsSavingAgents] = useState(false);

  // 删除 Modal 状态
  const [isDeleteModalOpen, setIsDeleteModalOpen] = useState(false);
  const [deletingProvider, setDeletingProvider] = useState<ModelProviderItem | null>(null);
  const [isDeleting, setIsDeleting] = useState(false);

  const [, setFeedback] = useFeedback();

  const [loadingDicts, setLoadingDicts] = useState(true);
  const [dictsLoadError, setDictsLoadError] = useState<string | null>(null);
  const [forbidden, setForbidden] = useState(false);

  // 1. 从 sys_dictionaries 加载受控下拉字典 (ai_model_type / ai_provider_brand / ai_llm_protocol)
  const fetchDicts = useCallback(async () => {
    setLoadingDicts(true);
    setDictsLoadError(null);
    try {
      const [typesRes, brandsRes, protosRes] = await Promise.all([
        dictService.listDictItems({ type: "ai_model_type", activeOnly: true, size: 200 }),
        dictService.listDictItems({ type: "ai_provider_brand", activeOnly: true, size: 200 }),
        dictService.listDictItems({ type: "ai_llm_protocol", activeOnly: true, size: 200 }),
      ]);
      setTypeItems(typesRes.items || []);
      setBrandItems(brandsRes.items || []);
      setProtocolItems(protosRes.items || []);
    } catch (err: unknown) {
      const msg = getErrorMessage(err, "无法加载模型类别与厂商受控字典");
      setDictsLoadError(msg);
      setFeedback({
        variant: "error",
        title: "模型受控字典加载失败",
        message: msg,
      });
    } finally {
      setLoadingDicts(false);
    }
  }, [setFeedback]);

  // 2. 加载模型服务商列表
  const fetchProviders = useCallback(async () => {
    setLoading(true);
    setForbidden(false);
    try {
      const res = await aiService.listProviders({
        page,
        size: pageSize,
        modelTypeId: selectedTypeId || undefined,
        activeOnly: false,
      });
      setProviders(res.items || []);
      setTotalProviders(res.total || 0);
    } catch (err: unknown) {
      if (err instanceof ApiError && err.code === 403) {
        setForbidden(true);
      }
      setFeedback({
        variant: "error",
        title: "加载模型列表失败",
        message: getErrorMessage(err, "请求异常"),
      });
    } finally {
      setLoading(false);
    }
  }, [page, pageSize, selectedTypeId, setFeedback]);

  const fetchAgents = useCallback(async () => {
    try {
      const res = await aiService.listAgents({ page: 1, size: 200 });
      setAgents(res.items || []);
    } catch {
      // 由穿梭框按需展示空态
    }
  }, []);

  useEffect(() => {
    fetchDicts();
    fetchAgents();
  }, [fetchDicts, fetchAgents]);

  useEffect(() => {
    fetchProviders();
  }, [fetchProviders]);

  const cloudBrandItems = brandItems.filter(
    (b) => b.item_code.toLowerCase() !== "local",
  );
  const selectedFormTypeCode =
    typeItems.find((t) => t.id === formModelTypeId)?.item_code?.toLowerCase() || "";
  const requiresProtocol =
    !formIsLocal && PROTOCOL_REQUIRED_TYPES.has(selectedFormTypeCode);

  const parseConfigJsonOrNotify = (): Record<string, unknown> | null => {
    if (!formConfigJson.trim()) return {};
    try {
      const raw = JSON.parse(formConfigJson);
      if (!raw || typeof raw !== "object" || Array.isArray(raw)) {
        throw new Error("not-object");
      }
      return raw as Record<string, unknown>;
    } catch {
      setFeedback({
        variant: "error",
        title: "配置 JSON 格式错误",
        message: "配置必须是合法的 JSON 对象格式（如 {}）",
      });
      return null;
    }
  };

  // 打开新建弹窗
  const handleOpenCreate = () => {
    setIsCreating(true);
    setEditingId(null);
    setFormIsLocal(false);
    setFormName("");
    setFormBrandId(cloudBrandItems[0]?.id || "");
    setFormModelTypeId(selectedTypeId || typeItems[0]?.id || "");
    setFormProtocolId(protocolItems[0]?.id || "");
    setFormModelName("");
    setFormApiUrl("");
    setFormApiKey("");
    setHasExistingKey(false);
    setFormIsActive(true);
    setFormConfigJson("");
    setFeedback(null);
    setIsModalOpen(true);
  };

  // 打开编辑弹窗
  const handleOpenEdit = (p: ModelProviderItem) => {
    const isLocalMode = Boolean(p.is_local);
    setIsCreating(false);
    setEditingId(p.id);
    setFormIsLocal(isLocalMode);
    setFormName(p.name || "");
    setFormBrandId(
      isLocalMode
        ? cloudBrandItems[0]?.id || ""
        : p.provider_brand_id || cloudBrandItems[0]?.id || "",
    );
    setFormModelTypeId(p.model_type_id);
    setFormProtocolId(p.api_protocol_id || protocolItems[0]?.id || "");
    setFormModelName(p.model_name || "");
    setFormApiUrl(p.api_url || "");
    setFormApiKey("");
    setHasExistingKey(Boolean(p.api_key));
    setFormIsActive(p.is_active);
    setFormConfigJson(
      p.config_payload && Object.keys(p.config_payload).length > 0
        ? JSON.stringify(p.config_payload, null, 2)
        : "",
    );
    setFeedback(null);
    setIsModalOpen(true);
  };

  // 测试云端模型连接
  const handleTestConnection = async () => {
    if (formIsLocal) return;

    if (
      !formModelTypeId ||
      !formBrandId ||
      !formModelName.trim() ||
      !formApiUrl.trim()
    ) {
      setFeedback({
        variant: "error",
        title: "无法发起测试",
        message: "请先填写厂商、模型类别、模型与接口地址",
      });
      return;
    }

    if (requiresProtocol && !formProtocolId) {
      setFeedback({
        variant: "error",
        title: "无法发起测试",
        message: "请选择兼容接口",
      });
      return;
    }

    if ((isCreating || !hasExistingKey) && !formApiKey.trim()) {
      setFeedback({
        variant: "error",
        title: "无法发起测试",
        message: "请输入 API Key",
      });
      return;
    }

    const parsedConfig = parseConfigJsonOrNotify();
    if (!parsedConfig) return;

    setIsTesting(true);
    try {
      const res = await aiService.testProvider({
        provider_id: isCreating ? null : editingId,
        is_local: false,
        model_type_id: formModelTypeId,
        provider_brand_id: formBrandId,
        api_protocol_id: requiresProtocol ? formProtocolId : null,
        model_name: formModelName.trim(),
        api_url: formApiUrl.trim(),
        api_key: formApiKey.trim() || undefined,
        config_payload: parsedConfig,
      });
      setFeedback({
        variant: "success",
        title: "测试通过",
        message: `${res.detail}（${res.latency_ms}ms）`,
      });
    } catch (err: unknown) {
      setFeedback({
        variant: "error",
        title: "测试未通过",
        message: getErrorMessage(err, "连接或鉴权测试失败"),
      });
    } finally {
      setIsTesting(false);
    }
  };

  // 保存新建 / 编辑
  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    if (isSaving || isTesting) return;
    if (loadingDicts || dictsLoadError) {
      setFeedback({
        variant: "error",
        title: "受控字典尚未就绪",
        message: dictsLoadError || "正在加载模型类别与厂商字典，请稍候重试",
      });
      return;
    }

    if (!formModelTypeId || !formName.trim() || !formModelName.trim()) {
      setFeedback({
        variant: "error",
        title: "表单校验未通过",
        message: "模型类别、名称与模型均为必填项",
      });
      return;
    }

    if (!formIsLocal) {
      if (!formBrandId || !formApiUrl.trim()) {
        setFeedback({
          variant: "error",
          title: "表单校验未通过",
          message: "云端模型的厂商与接口地址均为必填项",
        });
        return;
      }
      if (requiresProtocol && !formProtocolId) {
        setFeedback({
          variant: "error",
          title: "表单校验未通过",
          message: "请选择兼容接口",
        });
        return;
      }
      if ((isCreating || !hasExistingKey) && !formApiKey.trim()) {
        setFeedback({
          variant: "error",
          title: "表单校验未通过",
          message: "请输入 API Key",
        });
        return;
      }
    }

    const parsedConfig = parseConfigJsonOrNotify();
    if (!parsedConfig) return;

    setIsSaving(true);
    try {
      if (isCreating) {
        if (formIsLocal) {
          await aiService.createProvider({
            name: formName.trim(),
            is_local: true,
            model_type_id: formModelTypeId,
            model_name: formModelName.trim(),
            is_active: formIsActive,
            config_payload: parsedConfig,
          });
        } else {
          await aiService.createProvider({
            name: formName.trim(),
            is_local: false,
            model_type_id: formModelTypeId,
            provider_brand_id: formBrandId,
            api_protocol_id: requiresProtocol ? formProtocolId : null,
            model_name: formModelName.trim(),
            api_url: formApiUrl.trim(),
            api_key: formApiKey.trim(),
            is_active: formIsActive,
            config_payload: parsedConfig,
          });
        }
        setFeedback({
          variant: "success",
          title: "保存成功",
          message: `已创建${formIsLocal ? "本地" : "云端"}模型配置: ${formName.trim()}`,
        });
      } else if (editingId) {
        if (formIsLocal) {
          await aiService.updateProvider(editingId, {
            name: formName.trim(),
            is_local: true,
            model_type_id: formModelTypeId,
            model_name: formModelName.trim(),
            is_active: formIsActive,
            config_payload: parsedConfig,
          });
        } else {
          await aiService.updateProvider(editingId, {
            name: formName.trim(),
            is_local: false,
            model_type_id: formModelTypeId,
            provider_brand_id: formBrandId,
            api_protocol_id: requiresProtocol ? formProtocolId : null,
            model_name: formModelName.trim(),
            api_url: formApiUrl.trim(),
            api_key: formApiKey.trim() || undefined,
            is_active: formIsActive,
            config_payload: parsedConfig,
          });
        }
        setFeedback({
          variant: "success",
          title: "保存成功",
          message: `已更新${formIsLocal ? "本地" : "云端"}模型配置: ${formName.trim()}`,
        });
      }
      setIsModalOpen(false);
      await fetchProviders();
    } catch (err: unknown) {
      setFeedback({
        variant: "error",
        title: "保存失败",
        message: getErrorMessage(err, "请求异常"),
      });
    } finally {
      setIsSaving(false);
    }
  };

  // 打开关联智能体穿梭框弹窗
  const handleOpenAgentsModal = (p: ModelProviderItem) => {
    setAgentsModalProvider(p);
    setAgentsModalSelected((p.agents || []).map((a) => a.agent_id));
  };

  // 保存关联智能体
  const handleSaveProviderAgents = async () => {
    if (!agentsModalProvider || isSavingAgents) return;
    setIsSavingAgents(true);
    try {
      await aiService.updateProviderAgents(
        agentsModalProvider.id,
        agentsModalSelected,
      );
      setAgentsModalProvider(null);
      setFeedback({
        variant: "success",
        title: "关联智能体已更新",
        message: `模型 [${agentsModalProvider.name}] 已关联 ${agentsModalSelected.length} 个智能体。`,
      });
      await fetchProviders();
    } catch (err: unknown) {
      setFeedback({
        variant: "error",
        title: "保存失败",
        message: getErrorMessage(err, "未能更新模型关联的智能体"),
      });
    } finally {
      setIsSavingAgents(false);
    }
  };

  // 打开删除确认
  const handleOpenDelete = (p: ModelProviderItem) => {
    setDeletingProvider(p);
    setIsDeleteModalOpen(true);
  };

  // 执行删除
  const handleConfirmDelete = async () => {
    if (!deletingProvider) return;
    setIsDeleting(true);
    try {
      await aiService.deleteProvider(deletingProvider.id);
      setFeedback({
        variant: "success",
        title: "删除模型成功",
        message: `已成功删除模型: ${deletingProvider.name}`,
      });
      setIsDeleteModalOpen(false);
      await fetchProviders();
    } catch (err: unknown) {
      setFeedback({
        variant: "error",
        title: "删除模型失败",
        message: getErrorMessage(err, "请求异常"),
      });
      setIsDeleteModalOpen(false);
    } finally {
      setIsDeleting(false);
    }
  };

  return (
    <>
      <PageMeta
        title="模型管理 | 小灵"
        description="管理接入的云端与宿主机本地语音、视觉及大语言模型实例"
      />

      <div className="space-y-6">
        <div className="rounded-2xl border border-gray-200 bg-white p-5 lg:p-6 dark:border-gray-800 dark:bg-white/[0.03]">
          {/* Header Controls */}
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 mb-6">
            <div>
              <h3 className="text-[15px] font-semibold text-gray-800 dark:text-white">
                模型配置
              </h3>
            </div>

            <div className="flex flex-wrap items-center gap-3">
              {/* 模型类别 Dropdown 下拉过滤 */}
              <div>
                <select
                  value={selectedTypeId}
                  onChange={(e) => {
                    setSelectedTypeId(e.target.value);
                    setPage(1);
                  }}
                  aria-label="筛选模型类别"
                  className="px-3 py-1.5 text-[12.5px] rounded-lg border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800 text-gray-800 dark:text-gray-200 focus:outline-none focus:border-brand-500 cursor-pointer"
                >
                  {typeItems.map((t) => (
                    <option key={t.id} value={t.id}>
                      {t.item_code}
                    </option>
                  ))}
                  <option value="">全部</option>
                </select>
              </div>

              <button
                type="button"
                onClick={handleOpenCreate}
                className="px-3.5 py-1.5 rounded-lg bg-brand-500 hover:bg-brand-600 text-white text-[12.5px] font-medium transition shrink-0 cursor-pointer shadow-xs"
              >
                + 新增
              </button>
            </div>
          </div>

          {/* 表格 */}
          {loading ? (
            <div className="flex justify-center py-12">
              <SpinnerTwo />
            </div>
          ) : providers.length === 0 ? (
            <div className="text-center py-12 text-[13px] text-gray-400 border border-dashed border-gray-200 dark:border-gray-800 rounded-xl">
              {forbidden ? "当前角色无权查看该模块数据。" : "未找到匹配的模型配置。"}
            </div>
          ) : (
            <>
              <TableContainer>
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableCell isHeader>部署模式</TableCell>
                      <TableCell isHeader>厂商</TableCell>
                      <TableCell isHeader>模型类别</TableCell>
                      <TableCell isHeader>兼容接口</TableCell>
                      <TableCell isHeader>名称</TableCell>
                      <TableCell isHeader>模型</TableCell>
                      <TableCell isHeader>接口地址</TableCell>
                      <TableCell isHeader>状态</TableCell>
                      <TableCell isHeader>关联智能体</TableCell>
                      <TableCell isHeader>操作</TableCell>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {providers.map((p) => {
                      const isLocal = Boolean(p.is_local);
                      const boundAgents = p.agents || [];
                      const agentCount = boundAgents.length;
                      const agentTooltip =
                        agentCount > 0
                          ? boundAgents.map((a) => a.name).join(" / ")
                          : "点击配置关联智能体";
                      return (
                        <TableRow key={p.id}>
                          <TableCell className="whitespace-nowrap">
                            <Badge color={isLocal ? "light" : "primary"}>
                              {isLocal ? "本地" : "云端"}
                            </Badge>
                          </TableCell>
                          <TableCell
                            tone={isLocal ? "muted" : "primary"}
                            className="whitespace-nowrap"
                          >
                            {p.brand_name || "-"}
                          </TableCell>
                          <TableCell tone="muted" className="whitespace-nowrap">
                            {(p.model_type || "").toUpperCase()}
                          </TableCell>
                          <TableCell tone="muted" className="whitespace-nowrap">
                            {isLocal ? "-" : p.api_protocol || "-"}
                          </TableCell>
                          <TableCell className="whitespace-nowrap">
                            {p.name}
                          </TableCell>
                          <TableCell
                            tone={isLocal ? "muted" : "primary"}
                            className="whitespace-nowrap"
                          >
                            {p.model_name || "-"}
                          </TableCell>
                          <TableCell
                            tone="muted"
                            className="max-w-[220px] truncate"
                          >
                            <span title={isLocal ? "" : p.api_url || ""}>
                              {isLocal ? "-" : p.api_url || "-"}
                            </span>
                          </TableCell>
                          <TableCell>
                            <Badge color={p.is_active ? "success" : "light"}>
                              {p.is_active ? "正常" : "停用"}
                            </Badge>
                          </TableCell>
                          <TableCell className="whitespace-nowrap">
                            <ActionBadge
                              active={agentCount > 0}
                              onClick={() => handleOpenAgentsModal(p)}
                              title={agentTooltip}
                            >
                              {`${agentCount} 个智能体`}
                            </ActionBadge>
                          </TableCell>
                          <TableCell className="whitespace-nowrap">
                            <div className="inline-flex items-center gap-1.5">
                              <TableActionButton
                                tone="primary"
                                onClick={() => handleOpenEdit(p)}
                                title="编辑模型"
                              >
                                编辑
                              </TableActionButton>
                              <TableActionButton
                                tone="danger"
                                onClick={() => handleOpenDelete(p)}
                                title="删除模型"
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
                total={totalProviders}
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

      {/* 新增 / 编辑 Modal */}
      <Modal
        isOpen={isModalOpen}
        onClose={() => !isSaving && !isTesting && setIsModalOpen(false)}
        className="max-w-xl p-6"
      >
        <div className="space-y-4">
          <div className="border-b border-gray-100 dark:border-gray-800 pb-3 flex items-center justify-between gap-3">
            <h3 className="text-[15px] font-semibold text-gray-800 dark:text-white">
              {isCreating ? "新增模型" : "编辑模型"}
            </h3>

            {/* 云端 / 本地部署模式切换 */}
            <div className="inline-flex items-center rounded-xl bg-gray-100 dark:bg-gray-800 p-1">
              <button
                type="button"
                onClick={() => setFormIsLocal(false)}
                className={`px-3 py-1 rounded-lg text-[12.5px] font-medium transition cursor-pointer ${
                  !formIsLocal
                    ? "bg-white dark:bg-gray-900 text-brand-600 dark:text-brand-400 shadow-2xs"
                    : "text-gray-500 dark:text-gray-400 hover:text-gray-700 dark:hover:text-gray-200"
                }`}
              >
                云端
              </button>
              <button
                type="button"
                onClick={() => setFormIsLocal(true)}
                className={`px-3 py-1 rounded-lg text-[12.5px] font-medium transition cursor-pointer ${
                  formIsLocal
                    ? "bg-white dark:bg-gray-900 text-brand-600 dark:text-brand-400 shadow-2xs"
                    : "text-gray-500 dark:text-gray-400 hover:text-gray-700 dark:hover:text-gray-200"
                }`}
              >
                本地
              </button>
            </div>
          </div>

          <form onSubmit={handleSave} className="space-y-3.5">
            {formIsLocal ? (
              /* ================= 本地模式：模型类别、名称、模型（目录名）、状态、JSON 配置 ================= */
              <>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  <div>
                    <Label className="text-[12.5px]">
                      模型类别 <span className="text-red-500">*</span>
                    </Label>
                    <select
                      value={formModelTypeId}
                      onChange={(e) => setFormModelTypeId(e.target.value)}
                      className="w-full h-10 px-3 text-[13px] rounded-xl border border-gray-200 bg-white text-gray-800 dark:border-gray-800 dark:bg-gray-900 dark:text-gray-200 focus:outline-none focus:ring-2 focus:ring-brand-500/20 cursor-pointer"
                      required
                    >
                      <option value="">请选择模型类别</option>
                      {typeItems.map((t) => (
                        <option key={t.id} value={t.id}>
                          {t.item_code}
                        </option>
                      ))}
                    </select>
                  </div>

                  <div>
                    <Label className="text-[12.5px]">
                      模型 <span className="text-red-500">*</span>
                    </Label>
                    <Input
                      value={formModelName}
                      onChange={(e) => setFormModelName(e.target.value)}
                      placeholder="对应 models/ 下目录名，如 SenseVoiceSmall"
                      className="text-[13px]"
                      required
                    />
                  </div>
                </div>

                <div>
                  <Label className="text-[12.5px]">
                    名称 <span className="text-red-500">*</span>
                  </Label>
                  <Input
                    value={formName}
                    onChange={(e) => setFormName(e.target.value)}
                    placeholder="自定义显示名称，如：本地中文语音识别"
                    className="text-[13px]"
                    required
                  />
                </div>

                <div>
                  <Label className="text-[12.5px]">状态</Label>
                  <div className="flex items-center gap-4 mt-1.5">
                    <label className="inline-flex items-center gap-2 cursor-pointer">
                      <input
                        type="radio"
                        name="provider_is_active"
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
                        name="provider_is_active"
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
                  <Label className="text-[12.5px]">配置(JSON格式)</Label>
                  <textarea
                    rows={5}
                    value={formConfigJson}
                    onChange={(e) => setFormConfigJson(e.target.value)}
                    placeholder='填写本地模型运行参数 JSON，例如 {"threshold": 0.5}'
                    className="w-full p-2.5 font-mono text-[12px] rounded-xl border border-gray-200 bg-white text-gray-800 dark:border-gray-800 dark:bg-gray-900 dark:text-gray-200 focus:outline-none focus:ring-2 focus:ring-brand-500/20"
                  />
                </div>
              </>
            ) : (
              /* ================= 云端模式：100% 对齐 VoiceAI ================= */
              <>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  <div>
                    <Label className="text-[12.5px]">
                      厂商 <span className="text-red-500">*</span>
                    </Label>
                    <select
                      value={formBrandId}
                      onChange={(e) => setFormBrandId(e.target.value)}
                      className="w-full h-10 px-3 text-[13px] rounded-xl border border-gray-200 bg-white text-gray-800 dark:border-gray-800 dark:bg-gray-900 dark:text-gray-200 focus:outline-none focus:ring-2 focus:ring-brand-500/20 cursor-pointer"
                      required
                    >
                      <option value="">请选择厂商</option>
                      {cloudBrandItems.map((b) => (
                        <option key={b.id} value={b.id}>
                          {b.item_code}
                        </option>
                      ))}
                    </select>
                  </div>

                  <div>
                    <Label className="text-[12.5px]">
                      模型类别 <span className="text-red-500">*</span>
                    </Label>
                    <select
                      value={formModelTypeId}
                      onChange={(e) => setFormModelTypeId(e.target.value)}
                      className="w-full h-10 px-3 text-[13px] rounded-xl border border-gray-200 bg-white text-gray-800 dark:border-gray-800 dark:bg-gray-900 dark:text-gray-200 focus:outline-none focus:ring-2 focus:ring-brand-500/20 cursor-pointer"
                      required
                    >
                      <option value="">请选择模型类别</option>
                      {typeItems.map((t) => (
                        <option key={t.id} value={t.id}>
                          {t.item_code}
                        </option>
                      ))}
                    </select>
                  </div>
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  <div>
                    <Label className="text-[12.5px]">
                      名称 <span className="text-red-500">*</span>
                    </Label>
                    <Input
                      value={formName}
                      onChange={(e) => setFormName(e.target.value)}
                      placeholder="请输入名称"
                      className="text-[13px]"
                      required
                    />
                  </div>

                  <div>
                    <Label className="text-[12.5px]">
                      模型 <span className="text-red-500">*</span>
                    </Label>
                    <Input
                      value={formModelName}
                      onChange={(e) => setFormModelName(e.target.value)}
                      placeholder="请输入模型标识"
                      className="text-[13px]"
                      required
                    />
                  </div>
                </div>

                {requiresProtocol ? (
                  <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                    <div>
                      <Label className="text-[12.5px]">
                        兼容接口 <span className="text-red-500">*</span>
                      </Label>
                      <select
                        value={formProtocolId}
                        onChange={(e) => setFormProtocolId(e.target.value)}
                        className="w-full h-10 px-3 text-[13px] rounded-xl border border-gray-200 bg-white text-gray-800 dark:border-gray-800 dark:bg-gray-900 dark:text-gray-200 focus:outline-none focus:ring-2 focus:ring-brand-500/20 cursor-pointer"
                        required
                      >
                        {protocolItems.map((proto) => (
                          <option key={proto.id} value={proto.id}>
                            {proto.item_code}
                          </option>
                        ))}
                      </select>
                    </div>

                    <div className="sm:col-span-2">
                      <Label className="text-[12.5px]">
                        接口地址 <span className="text-red-500">*</span>
                      </Label>
                      <Input
                        value={formApiUrl}
                        onChange={(e) => setFormApiUrl(e.target.value)}
                        placeholder="https://..."
                        className="text-[13px]"
                        required
                      />
                    </div>
                  </div>
                ) : (
                  <div>
                    <Label className="text-[12.5px]">
                      接口地址 <span className="text-red-500">*</span>
                    </Label>
                    <Input
                      value={formApiUrl}
                      onChange={(e) => setFormApiUrl(e.target.value)}
                      placeholder="https://... 或 wss://..."
                      className="text-[13px]"
                      required
                    />
                  </div>
                )}

                <div>
                  <Label className="text-[12.5px]">
                    API Key {(isCreating || !hasExistingKey) && <span className="text-red-500">*</span>}
                  </Label>
                  <Input
                    type="password"
                    value={formApiKey}
                    onChange={(e) => setFormApiKey(e.target.value)}
                    placeholder={
                      !isCreating && hasExistingKey
                        ? "已配置密钥，留空表示不修改"
                        : "请输入 API Key"
                    }
                    className="text-[13px]"
                    required={isCreating || !hasExistingKey}
                  />
                </div>

                <div>
                  <Label className="text-[12.5px]">状态</Label>
                  <div className="flex items-center gap-4 mt-1.5">
                    <label className="inline-flex items-center gap-2 cursor-pointer">
                      <input
                        type="radio"
                        name="provider_is_active"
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
                        name="provider_is_active"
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
                  <Label className="text-[12.5px]">配置(JSON格式)</Label>
                  <textarea
                    rows={4}
                    value={formConfigJson}
                    onChange={(e) => setFormConfigJson(e.target.value)}
                    placeholder="选填，例如 {}"
                    className="w-full p-2.5 font-mono text-[12px] rounded-xl border border-gray-200 bg-white text-gray-800 dark:border-gray-800 dark:bg-gray-900 dark:text-gray-200 focus:outline-none focus:ring-2 focus:ring-brand-500/20"
                  />
                </div>
              </>
            )}

            <div className="flex items-center justify-between gap-3 pt-3 border-t border-gray-100 dark:border-gray-800">
              <div>
                {!formIsLocal && (
                  <Button
                    variant="outline"
                    type="button"
                    onClick={handleTestConnection}
                    disabled={isSaving || isTesting}
                    className="text-[13px] cursor-pointer"
                  >
                    {isTesting ? "测试中..." : "测试连接"}
                  </Button>
                )}
              </div>
              <div className="flex items-center gap-3">
                <Button
                  variant="outline"
                  type="button"
                  onClick={() => setIsModalOpen(false)}
                  disabled={isSaving || isTesting}
                  className="text-[13px] cursor-pointer"
                >
                  取消
                </Button>
                <Button
                  type="submit"
                  disabled={isSaving || isTesting || loadingDicts || Boolean(dictsLoadError)}
                  className="bg-brand-500 hover:bg-brand-600 text-white text-[13px] cursor-pointer"
                >
                  {isSaving ? "正在保存..." : "保存"}
                </Button>
              </div>
            </div>
          </form>
        </div>
      </Modal>

      {/* 关联智能体穿梭框 Modal */}
      <Modal
        isOpen={Boolean(agentsModalProvider)}
        onClose={() => !isSavingAgents && setAgentsModalProvider(null)}
        className="max-w-4xl p-6"
      >
        <div className="space-y-4">
          <div className="flex items-center gap-2.5 flex-wrap">
            <h3 className="text-[16px] font-semibold text-gray-800 dark:text-white">
              {agentsModalProvider?.name}
            </h3>
            {agentsModalProvider && (
              <Badge color={agentsModalProvider.is_local ? "light" : "primary"}>
                {agentsModalProvider.is_local ? "本地" : "云端"}
              </Badge>
            )}
            {agentsModalProvider && (
              <Badge color={agentsModalProvider.is_active ? "success" : "light"}>
                {agentsModalProvider.is_active ? "正常" : "停用"}
              </Badge>
            )}
          </div>

          <div>
            <Label className="mb-2">关联智能体</Label>
            <AgentTransfer
              allAgents={agents}
              selectedAgentIds={agentsModalSelected}
              onChange={setAgentsModalSelected}
            />
          </div>

          <div className="flex justify-end gap-3 pt-2 border-t border-gray-100 dark:border-gray-800">
            <Button
              variant="outline"
              type="button"
              onClick={() => setAgentsModalProvider(null)}
              disabled={isSavingAgents}
              className="text-[13px] cursor-pointer"
            >
              取消
            </Button>
            <Button
              type="button"
              onClick={handleSaveProviderAgents}
              disabled={isSavingAgents}
              className="bg-brand-500 hover:bg-brand-600 text-white text-[13px] cursor-pointer"
            >
              {isSavingAgents ? "正在保存..." : "保存"}
            </Button>
          </div>
        </div>
      </Modal>

      {/* 删除确认 Modal */}
      <ConfirmModal
        isOpen={isDeleteModalOpen}
        onClose={() => !isDeleting && setIsDeleteModalOpen(false)}
        onConfirm={handleConfirmDelete}
        title="确认删除模型配置？"
        loading={isDeleting}
        loadingText="正在删除..."
        description={
          <>
            您即将删除模型实例{" "}
            <span className="font-mono font-bold text-red-500">
              {deletingProvider?.name}
            </span>
            。若有任何智能体正在引用该模型，系统将拒绝删除并提示先解除绑定。
          </>
        }
      />
    </>
  );
}
