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
import Badge, { BadgeColor } from "../../../components/ui/badge/Badge";
import ActionBadge from "../../../components/ui/badge/ActionBadge";
import TableActionButton from "../../../components/ui/button/TableActionButton";
import Button from "../../../components/ui/button/Button";
import { Modal, ConfirmModal } from "../../../components/ui/modal";
import Input from "../../../components/form/input/InputField";
import TextArea from "../../../components/form/input/TextArea";
import Label from "../../../components/form/Label";
import Pagination from "../../../components/ui/pagination/Pagination";
import SpinnerTwo from "../../../components/ui/spinner/SpinnerTwo";
import AgentTransfer from "../../../components/ui/transfer/AgentTransfer";
import {
  aiService,
  AgentItem,
  McpToolItem,
  McpTransportType,
} from "../../../services/aiService";
import { ApiError, getErrorMessage } from "../../../services/apiClient";
import { useDebouncedValue } from "../../../hooks/useDebouncedValue";
import { useFeedback } from "../../../hooks/useFeedback";
import { SearchIcon } from "../../../icons";

const TRANSPORT_OPTIONS: { value: McpTransportType; label: string }[] = [
  { value: "streamable-http", label: "Streamable HTTP" },
  { value: "sse", label: "SSE" },
  { value: "stdio", label: "STDIO" },
];

const TRANSPORT_BADGE_COLOR: Record<string, BadgeColor> = {
  "streamable-http": "primary",
  sse: "success",
  stdio: "warning",
};

const TRANSPORT_SHORT_LABEL: Record<string, string> = {
  "streamable-http": "Streamable HTTP",
  sse: "SSE",
  stdio: "STDIO",
};

export default function McpToolsPage() {
  const [loading, setLoading] = useState(true);
  const [tools, setTools] = useState<McpToolItem[]>([]);
  const [totalTools, setTotalTools] = useState(0);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const [selectedTransport, setSelectedTransport] = useState("");
  const [searchTerm, setSearchTerm] = useState("");
  const debouncedSearchTerm = useDebouncedValue(searchTerm, 300);
  const [forbidden, setForbidden] = useState(false);

  // 新增 / 编辑 Modal 状态
  const [isModalOpen, setIsModalOpen] = useState(false);
  const [isCreating, setIsCreating] = useState(false);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [formName, setFormName] = useState("");
  const [formTransport, setFormTransport] =
    useState<McpTransportType>("streamable-http");
  const [formEndpointUrl, setFormEndpointUrl] = useState("");
  const [formAuthToken, setFormAuthToken] = useState("");
  const [hasExistingToken, setHasExistingToken] = useState(false);
  const [clearToken, setClearToken] = useState(false);
  const [formConfigJson, setFormConfigJson] = useState("{}");
  const [formIsActive, setFormIsActive] = useState(true);
  const [isSaving, setIsSaving] = useState(false);
  const [isTesting, setIsTesting] = useState(false);
  const [modalNotice, setModalNotice] = useState<{
    ok: boolean;
    text: string;
  } | null>(null);

  // 关联智能体穿梭框 Modal 状态
  const [agents, setAgents] = useState<AgentItem[]>([]);
  const [agentsModalTool, setAgentsModalTool] = useState<McpToolItem | null>(
    null,
  );
  const [agentsModalSelected, setAgentsModalSelected] = useState<string[]>([]);
  const [isSavingAgents, setIsSavingAgents] = useState(false);

  // 删除 Modal 状态
  const [isDeleteModalOpen, setIsDeleteModalOpen] = useState(false);
  const [deletingTool, setDeletingTool] = useState<McpToolItem | null>(null);
  const [isDeleting, setIsDeleting] = useState(false);

  const [, setFeedback] = useFeedback();

  const fetchTools = useCallback(async () => {
    setLoading(true);
    setForbidden(false);
    try {
      const res = await aiService.listMcpTools({
        page,
        size: pageSize,
        transport: selectedTransport || undefined,
        search: debouncedSearchTerm,
        activeOnly: false,
      });
      setTools(res.items || []);
      setTotalTools(res.total || 0);
    } catch (err: unknown) {
      if (err instanceof ApiError && err.code === 403) {
        setForbidden(true);
      }
      setFeedback({
        variant: "error",
        title: "加载 MCP 工具列表失败",
        message: getErrorMessage(err, "未能获取 MCP 工具注册库"),
      });
    } finally {
      setLoading(false);
    }
  }, [page, pageSize, selectedTransport, debouncedSearchTerm, setFeedback]);

  const fetchAgents = useCallback(async () => {
    try {
      const res = await aiService.listAgents({ page: 1, size: 200 });
      setAgents(res.items || []);
    } catch {
      // 由穿梭框按需展示空态
    }
  }, []);

  useEffect(() => {
    fetchAgents();
  }, [fetchAgents]);

  useEffect(() => {
    fetchTools();
  }, [fetchTools]);

  const parseConfigPayload = (): Record<string, unknown> | null => {
    const trimmed = formConfigJson.trim();
    if (!trimmed) return {};
    try {
      const parsed = JSON.parse(trimmed);
      if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) {
        return parsed as Record<string, unknown>;
      }
      setModalNotice({
        ok: false,
        text: "扩展配置 JSON 必须是一个 JSON 对象（例如 {}）。",
      });
      return null;
    } catch {
      setModalNotice({
        ok: false,
        text: "扩展配置 JSON 语法格式不正确，请检查引号与逗号。",
      });
      return null;
    }
  };

  const handleOpenCreate = () => {
    setIsCreating(true);
    setEditingId(null);
    setFormName("");
    setFormTransport("streamable-http");
    setFormEndpointUrl("");
    setFormAuthToken("");
    setHasExistingToken(false);
    setClearToken(false);
    setFormConfigJson("{}");
    setFormIsActive(true);
    setModalNotice(null);
    setFeedback(null);
    setIsModalOpen(true);
  };

  const handleOpenEdit = (tool: McpToolItem) => {
    setIsCreating(false);
    setEditingId(tool.id);
    setFormName(tool.name || "");
    const tp = (tool.transport || "streamable-http") as McpTransportType;
    setFormTransport(tp);
    setFormEndpointUrl(tool.endpoint_url || "");
    setFormAuthToken("");
    setHasExistingToken(Boolean(tool.auth_token));
    setClearToken(false);
    setFormConfigJson(
      JSON.stringify(tool.config_payload || {}, null, 2),
    );
    setFormIsActive(tool.is_active !== false);
    setModalNotice(null);
    setFeedback(null);
    setIsModalOpen(true);
  };

  const handleTestConnection = async () => {
    if (isTesting) return;
    setModalNotice(null);
    const parsedConfig = parseConfigPayload();
    if (!parsedConfig) return;

    if (formTransport !== "stdio" && !formEndpointUrl.trim()) {
      setModalNotice({
        ok: false,
        text: "请先填写远程 MCP 端点地址 (Endpoint URL)。",
      });
      return;
    }

    setIsTesting(true);
    try {
      const tokenToSend = formAuthToken.trim()
        ? formAuthToken.trim()
        : !isCreating && hasExistingToken && !clearToken
          ? "***"
          : "";
      const res = await aiService.testMcpTool({
        tool_id: editingId,
        transport: formTransport,
        endpoint_url: formTransport === "stdio" ? "" : formEndpointUrl.trim(),
        auth_token: tokenToSend,
        config_payload: parsedConfig,
      });
      setModalNotice({
        ok: true,
        text: `${res.detail}（耗时 ${res.latency_ms}ms）`,
      });
    } catch (err: unknown) {
      setModalNotice({
        ok: false,
        text: getErrorMessage(err, "MCP 连接测试未通过"),
      });
    } finally {
      setIsTesting(false);
    }
  };

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    if (isSaving) return;
    setModalNotice(null);

    if (!formName.trim()) {
      setModalNotice({ ok: false, text: "MCP 工具名称不能为空。" });
      return;
    }
    if (formTransport !== "stdio" && !formEndpointUrl.trim()) {
      setModalNotice({
        ok: false,
        text: "远程 MCP 工具必须填写服务端点地址 (Endpoint URL)。",
      });
      return;
    }

    const parsedConfig = parseConfigPayload();
    if (!parsedConfig) return;

    setIsSaving(true);
    try {
      if (isCreating) {
        await aiService.createMcpTool({
          name: formName.trim(),
          transport: formTransport,
          endpoint_url:
            formTransport === "stdio" ? "" : formEndpointUrl.trim(),
          auth_token: formTransport === "stdio" ? "" : formAuthToken.trim(),
          config_payload: parsedConfig,
          is_active: formIsActive,
        });
        setFeedback({
          variant: "success",
          title: "新增 MCP 工具成功",
          message: `MCP 工具 [${formName.trim()}] 已加入工具库，可在智能体管理中按需挂载。`,
        });
      } else {
        if (!editingId) return;
        let authTokenParam: string | undefined = "***";
        if (formTransport === "stdio" || clearToken) {
          authTokenParam = "";
        } else if (formAuthToken.trim()) {
          authTokenParam = formAuthToken.trim();
        }
        await aiService.updateMcpTool(editingId, {
          name: formName.trim(),
          transport: formTransport,
          endpoint_url:
            formTransport === "stdio" ? "" : formEndpointUrl.trim(),
          auth_token: authTokenParam,
          config_payload: parsedConfig,
          is_active: formIsActive,
        });
        setFeedback({
          variant: "success",
          title: "更新 MCP 工具成功",
          message: `MCP 工具 [${formName.trim()}] 配置已更新。`,
        });
      }
      setIsModalOpen(false);
      await fetchTools();
    } catch (err: unknown) {
      setModalNotice({
        ok: false,
        text: getErrorMessage(err, "保存 MCP 工具失败"),
      });
    } finally {
      setIsSaving(false);
    }
  };

  const handleOpenAgentsModal = (tool: McpToolItem) => {
    setAgentsModalTool(tool);
    setAgentsModalSelected((tool.agents || []).map((a) => a.agent_id));
  };

  const handleSaveToolAgents = async () => {
    if (!agentsModalTool || isSavingAgents) return;
    setIsSavingAgents(true);
    try {
      await aiService.updateMcpToolAgents(
        agentsModalTool.id,
        agentsModalSelected,
      );
      setAgentsModalTool(null);
      setFeedback({
        variant: "success",
        title: "关联智能体已更新",
        message: `MCP 工具 [${agentsModalTool.name}] 已关联 ${agentsModalSelected.length} 个智能体。`,
      });
      await fetchTools();
    } catch (err: unknown) {
      setFeedback({
        variant: "error",
        title: "保存失败",
        message: getErrorMessage(err, "未能更新 MCP 工具关联的智能体"),
      });
    } finally {
      setIsSavingAgents(false);
    }
  };

  const handleOpenDelete = (tool: McpToolItem) => {
    setDeletingTool(tool);
    setIsDeleteModalOpen(true);
  };

  const handleConfirmDelete = async () => {
    if (!deletingTool || isDeleting) return;
    setIsDeleting(true);
    try {
      await aiService.deleteMcpTool(deletingTool.id);
      setIsDeleteModalOpen(false);
      setFeedback({
        variant: "success",
        title: "MCP 工具已删除",
        message: `已成功删除 MCP 工具: ${deletingTool.name}`,
      });
      await fetchTools();
    } catch (err: unknown) {
      setFeedback({
        variant: "error",
        title: "删除失败",
        message: getErrorMessage(err, "未能删除指定 MCP 工具"),
      });
      setIsDeleteModalOpen(false);
    } finally {
      setIsDeleting(false);
    }
  };

  return (
    <>
      <PageMeta
        title="MCP工具管理 | 小灵"
        description="统一管理可被多个语音智能体按需复用的外部 MCP 服务端点与工具实例"
      />

      <div className="space-y-6">
        <div className="rounded-2xl border border-gray-200 bg-white p-5 lg:p-6 dark:border-gray-800 dark:bg-white/[0.03]">
          {/* Header Controls */}
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 mb-6">
            <div>
              <h3 className="text-[15px] font-semibold text-gray-800 dark:text-white">
                MCP 工具库
              </h3>
            </div>

            <div className="flex flex-wrap items-center gap-3">
              <div className="relative">
                <SearchIcon className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-gray-400" />
                <input
                  type="text"
                  placeholder="搜索工具名称 / 端点地址..."
                  value={searchTerm}
                  onChange={(e) => {
                    setSearchTerm(e.target.value);
                    setPage(1);
                  }}
                  className="pl-8 pr-3 py-1.5 text-[12.5px] rounded-lg border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800 text-gray-800 dark:text-gray-200 placeholder-gray-400 focus:outline-none focus:border-brand-500 w-56"
                />
              </div>

              <select
                value={selectedTransport}
                onChange={(e) => {
                  setSelectedTransport(e.target.value);
                  setPage(1);
                }}
                aria-label="筛选传输协议"
                className="px-3 py-1.5 text-[12.5px] rounded-lg border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800 text-gray-800 dark:text-gray-200 focus:outline-none focus:border-brand-500 cursor-pointer"
              >
                <option value="">全部协议</option>
                {TRANSPORT_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>

              <button
                type="button"
                onClick={handleOpenCreate}
                className="px-3.5 py-1.5 rounded-lg bg-brand-500 hover:bg-brand-600 text-white text-[12.5px] font-medium transition shrink-0 cursor-pointer shadow-xs"
              >
                + 新增
              </button>
            </div>
          </div>

          {loading ? (
            <div className="flex justify-center py-12">
              <SpinnerTwo />
            </div>
          ) : tools.length === 0 ? (
            <div className="text-center py-12 text-[13px] text-gray-400 border border-dashed border-gray-200 dark:border-gray-800 rounded-xl">
              {forbidden
                ? "当前角色无权查看该模块数据。"
                : searchTerm || selectedTransport
                  ? "未找到匹配的 MCP 工具。"
                  : "暂无 MCP 工具，请点击上方按钮新增。"}
            </div>
          ) : (
            <>
              <TableContainer>
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableCell isHeader>工具名称</TableCell>
                      <TableCell isHeader>传输协议</TableCell>
                      <TableCell isHeader>服务端点 / 命令</TableCell>
                      <TableCell isHeader>鉴权凭证</TableCell>
                      <TableCell isHeader>状态</TableCell>
                      <TableCell isHeader>关联智能体</TableCell>
                      <TableCell isHeader>操作</TableCell>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {tools.map((tool) => {
                      const tp = (tool.transport || "streamable-http").toLowerCase();
                      const cmd =
                        typeof tool.config_payload?.command === "string"
                          ? tool.config_payload.command
                          : "";
                      const endpointDisplay =
                        tp === "stdio"
                          ? cmd
                            ? `${cmd} ${Array.isArray(tool.config_payload?.args) ? (tool.config_payload?.args as string[]).join(" ") : ""}`.trim()
                            : "-"
                          : tool.endpoint_url || "-";
                      const boundAgents = tool.agents || [];
                      const agentCount = boundAgents.length;
                      const agentTooltip =
                        agentCount > 0
                          ? boundAgents.map((a) => a.name).join(" / ")
                          : "点击配置关联智能体";

                      return (
                        <TableRow key={tool.id}>
                          <TableCell className="whitespace-nowrap font-medium">
                            {tool.name}
                          </TableCell>
                          <TableCell className="whitespace-nowrap">
                            <Badge
                              color={TRANSPORT_BADGE_COLOR[tp] || "primary"}
                            >
                              {TRANSPORT_SHORT_LABEL[tp] || tp.toUpperCase()}
                            </Badge>
                          </TableCell>
                          <TableCell
                            tone="muted"
                            className="max-w-md font-mono text-[12px]"
                          >
                            <p className="truncate" title={endpointDisplay}>
                              {endpointDisplay}
                            </p>
                          </TableCell>
                          <TableCell tone="muted" className="whitespace-nowrap">
                            {tool.auth_token ? "已配置 (Bearer)" : "无"}
                          </TableCell>
                          <TableCell className="whitespace-nowrap">
                            <Badge color={tool.is_active ? "success" : "light"}>
                              {tool.is_active ? "正常" : "停用"}
                            </Badge>
                          </TableCell>
                          <TableCell className="whitespace-nowrap">
                            <ActionBadge
                              active={agentCount > 0}
                              onClick={() => handleOpenAgentsModal(tool)}
                              title={agentTooltip}
                            >
                              {`${agentCount} 个智能体`}
                            </ActionBadge>
                          </TableCell>
                          <TableCell className="whitespace-nowrap">
                            <div className="inline-flex items-center gap-1.5">
                              <TableActionButton
                                tone="primary"
                                onClick={() => handleOpenEdit(tool)}
                              >
                                编辑
                              </TableActionButton>
                              <TableActionButton
                                tone="danger"
                                onClick={() => handleOpenDelete(tool)}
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
                total={totalTools}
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

      {/* 新增 / 编辑 MCP 工具 Modal */}
      <Modal
        isOpen={isModalOpen}
        onClose={() => !isSaving && !isTesting && setIsModalOpen(false)}
        className="max-w-2xl p-6"
      >
        <div className="space-y-4">
          <div className="border-b border-gray-100 dark:border-gray-800 pb-3">
            <h3 className="text-[15px] font-semibold text-gray-800 dark:text-white">
              {isCreating ? "新增 MCP 工具" : "编辑 MCP 工具"}
            </h3>
          </div>

          <form onSubmit={handleSave} className="space-y-4 pt-1">
            <div className="space-y-3.5 max-h-[65vh] overflow-y-auto pr-1.5">
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <Label>
                    工具名称 <span className="text-red-500">*</span>
                  </Label>
                  <Input
                    type="text"
                    value={formName}
                    onChange={(e) => setFormName(e.target.value)}
                    placeholder="例如: tavily 或 weather"
                    className="font-mono"
                    required
                  />
                </div>

                <div>
                  <Label>
                    传输协议 <span className="text-red-500">*</span>
                  </Label>
                  <select
                    value={formTransport}
                    onChange={(e) =>
                      setFormTransport(e.target.value as McpTransportType)
                    }
                    className="w-full h-11 rounded-lg border border-gray-300 dark:border-gray-700 bg-transparent px-3.5 py-2.5 text-sm text-gray-800 dark:text-white/90 focus:border-brand-300 focus:outline-hidden focus:ring-3 focus:ring-brand-500/10"
                  >
                    {TRANSPORT_OPTIONS.map((opt) => (
                      <option
                        key={opt.value}
                        value={opt.value}
                        className="dark:bg-gray-900"
                      >
                        {opt.label}
                      </option>
                    ))}
                  </select>
                </div>
              </div>

              <div>
                <Label>状态</Label>
                <div className="flex items-center gap-6 pt-1">
                  <label className="inline-flex items-center gap-2 cursor-pointer">
                    <input
                      type="radio"
                      name="mcp_tool_is_active"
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
                      name="mcp_tool_is_active"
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

              {formTransport !== "stdio" && (
                <>
                  <div>
                    <Label>
                      服务端点地址 (Endpoint URL){" "}
                      <span className="text-red-500">*</span>
                    </Label>
                    <Input
                      type="text"
                      value={formEndpointUrl}
                      onChange={(e) => setFormEndpointUrl(e.target.value)}
                      placeholder="例如: https://mcp.tavily.com/mcp?tavilyApiKey=..."
                      className="font-mono"
                    />
                  </div>

                  <div>
                    <div className="flex items-center justify-between">
                      <Label>Bearer 鉴权密钥 (可选)</Label>
                      {!isCreating && hasExistingToken && (
                        <label className="inline-flex items-center gap-1.5 text-[12px] text-gray-500 cursor-pointer">
                          <input
                            type="checkbox"
                            checked={clearToken}
                            onChange={(e) => setClearToken(e.target.checked)}
                            className="rounded border-gray-300"
                          />
                          清空原密钥
                        </label>
                      )}
                    </div>
                    <Input
                      type="password"
                      value={formAuthToken}
                      onChange={(e) => {
                        setFormAuthToken(e.target.value);
                        if (e.target.value) setClearToken(false);
                      }}
                      disabled={clearToken}
                      placeholder={
                        !isCreating && hasExistingToken
                          ? "已保存密钥 (留空保持不变，输入新值则覆盖)"
                          : "若 MCP 服务端需要 Authorization: Bearer <token>，请在此填写"
                      }
                    />
                  </div>
                </>
              )}

              <div>
                <Label>
                  扩展参数 JSON{" "}
                  <span className="text-[11.5px] font-normal text-gray-400">
                    {formTransport === "stdio"
                      ? '（必填 command / args，例如 {"command": "npx", "args": ["-y", "..."]}）'
                      : '（可选自定义 headers / timeout，例如 {"timeout": 30}）'}
                  </span>
                </Label>
                <TextArea
                  rows={5}
                  value={formConfigJson}
                  onChange={(val) => setFormConfigJson(val)}
                  placeholder='{"timeout": 30}'
                  className="font-mono text-[12.5px]"
                />
              </div>

              {modalNotice && (
                <div
                  className={`rounded-xl px-3.5 py-2.5 text-[12.5px] border ${
                    modalNotice.ok
                      ? "bg-emerald-50 text-emerald-700 border-emerald-200 dark:bg-emerald-500/10 dark:text-emerald-300 dark:border-emerald-500/20"
                      : "bg-red-50 text-red-600 border-red-200 dark:bg-red-500/10 dark:text-red-300 dark:border-red-500/20"
                  }`}
                >
                  {modalNotice.text}
                </div>
              )}
            </div>

            <div className="flex items-center justify-between gap-3 pt-3 border-t border-gray-100 dark:border-gray-800">
              <Button
                variant="outline"
                type="button"
                onClick={handleTestConnection}
                disabled={isTesting || isSaving}
                className="text-[13px]"
              >
                {isTesting ? "正在握手..." : "测试连接"}
              </Button>

              <div className="flex items-center gap-3">
                <Button
                  variant="outline"
                  type="button"
                  onClick={() => setIsModalOpen(false)}
                  disabled={isSaving || isTesting}
                  className="text-[13px]"
                >
                  取消
                </Button>
                <Button
                  type="submit"
                  disabled={isSaving || isTesting}
                  className="bg-brand-500 hover:bg-brand-600 text-white text-[13px]"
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
        isOpen={Boolean(agentsModalTool)}
        onClose={() => !isSavingAgents && setAgentsModalTool(null)}
        className="max-w-4xl p-6"
      >
        <div className="space-y-4">
          <div className="flex items-center gap-2.5 flex-wrap">
            <h3 className="text-[16px] font-semibold text-gray-800 dark:text-white">
              {agentsModalTool?.name}
            </h3>
            {agentsModalTool && (
              <Badge
                color={
                  TRANSPORT_BADGE_COLOR[
                    (agentsModalTool.transport || "streamable-http").toLowerCase()
                  ] || "primary"
                }
              >
                {TRANSPORT_SHORT_LABEL[
                  (agentsModalTool.transport || "streamable-http").toLowerCase()
                ] || agentsModalTool.transport.toUpperCase()}
              </Badge>
            )}
            {agentsModalTool && (
              <Badge color={agentsModalTool.is_active ? "success" : "light"}>
                {agentsModalTool.is_active ? "正常" : "停用"}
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
              onClick={() => setAgentsModalTool(null)}
              disabled={isSavingAgents}
              className="text-[13px] cursor-pointer"
            >
              取消
            </Button>
            <Button
              type="button"
              onClick={handleSaveToolAgents}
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
        onClose={() => setIsDeleteModalOpen(false)}
        onConfirm={handleConfirmDelete}
        title="确认删除 MCP 工具？"
        loading={isDeleting}
        loadingText="正在删除..."
        description={
          <>
            您即将从工具库删除 MCP 工具{" "}
            <span className="font-semibold text-red-500">
              {deletingTool?.name}
            </span>
            。若当前仍有智能体关联引用该工具，系统将阻止删除并提示解除绑定。
          </>
        }
      />
    </>
  );
}
