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
import TextArea from "../../../components/form/input/TextArea";
import Label from "../../../components/form/Label";
import Pagination from "../../../components/ui/pagination/Pagination";
import Badge from "../../../components/ui/badge/Badge";
import TableActionButton from "../../../components/ui/button/TableActionButton";
import SpinnerTwo from "../../../components/ui/spinner/SpinnerTwo";
import {
  settingsService,
  SystemSettingItem,
} from "../../../services/settingsService";
import { ApiError, getErrorMessage } from "../../../services/apiClient";
import { useDebouncedValue } from "../../../hooks/useDebouncedValue";
import { useFeedback } from "../../../hooks/useFeedback";
import { SearchIcon } from "../../../icons";
import { formatDateTime } from "../../../utils/date";

const STRICT_JSON_NUMBER_RE = /^-?(?:0|[1-9]\d*)(?:\.\d+)?$/;

export default function ConfigurationPage() {
  const [loading, setLoading] = useState(true);
  const [settings, setSettings] = useState<SystemSettingItem[]>([]);
  const [totalSettings, setTotalSettings] = useState(0);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const [searchKeyword, setSearchKeyword] = useState("");
  const debouncedSearchKeyword = useDebouncedValue(searchKeyword, 300);
  const [forbidden, setForbidden] = useState(false);

  // Edit / Create State
  const [isModalOpen, setIsModalOpen] = useState(false);
  const [isCreating, setIsCreating] = useState(false);
  const [editingKey, setEditingKey] = useState<string>("");
  const [formKey, setFormKey] = useState("");
  const [formValueText, setFormValueText] = useState("");
  const [formDesc, setFormDesc] = useState("");
  const [formIsActive, setFormIsActive] = useState(true);
  const [isSaving, setIsSaving] = useState(false);

  // Delete State
  const [isDeleteModalOpen, setIsDeleteModalOpen] = useState(false);
  const [deletingSetting, setDeletingSetting] = useState<SystemSettingItem | null>(null);
  const [isDeleting, setIsDeleting] = useState(false);

  const [, setFeedback] = useFeedback();

  const fetchSettings = useCallback(async () => {
    setLoading(true);
    setForbidden(false);
    try {
      const res = await settingsService.listSettings(
        page,
        pageSize,
        debouncedSearchKeyword,
      );
      setSettings(res.items || []);
      setTotalSettings(res.total || 0);
    } catch (err: unknown) {
      if (err instanceof ApiError && err.code === 403) {
        setForbidden(true);
      }
      setFeedback({
        variant: "error",
        title: "加载配置失败",
        message: getErrorMessage(err, "请求异常"),
      });
    } finally {
      setLoading(false);
    }
  }, [page, pageSize, debouncedSearchKeyword, setFeedback]);

  useEffect(() => {
    fetchSettings();
  }, [fetchSettings]);

  const handleOpenCreate = () => {
    setIsCreating(true);
    setEditingKey("");
    setFormKey("");
    setFormValueText("");
    setFormDesc("");
    setFormIsActive(true);
    setFeedback(null);
    setIsModalOpen(true);
  };

  const handleOpenEdit = (item: SystemSettingItem) => {
    setIsCreating(false);
    setEditingKey(item.key);
    setFormKey(item.key);
    setFormValueText(
      typeof item.value === "object"
        ? JSON.stringify(item.value, null, 2)
        : String(item.value ?? ""),
    );
    setFormDesc(item.description || "");
    setFormIsActive(item.is_active !== false);
    setFeedback(null);
    setIsModalOpen(true);
  };

  const handleOpenDelete = (item: SystemSettingItem) => {
    setDeletingSetting(item);
    setIsDeleteModalOpen(true);
  };

  const handleConfirmDelete = async () => {
    if (!deletingSetting || isDeleting) return;
    setIsDeleting(true);
    try {
      await settingsService.deleteSetting(deletingSetting.key);
      setFeedback({
        variant: "success",
        title: "配置已删除",
        message: `配置项 [${deletingSetting.key}] 已从系统永久移除`,
      });
      setIsDeleteModalOpen(false);
      setDeletingSetting(null);
      fetchSettings();
    } catch (err: unknown) {
      setFeedback({
        variant: "error",
        title: "删除失败",
        message: getErrorMessage(err, "未能删除配置"),
      });
    } finally {
      setIsDeleting(false);
    }
  };

  const handleSaveSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (isSaving) return;

    const cleanKey = formKey.trim();
    if (!cleanKey) {
      setFeedback({
        variant: "error",
        title: "配置键不能为空",
        message: "请输入配置键英文标识",
      });
      return;
    }

    let parsedValue: unknown = formValueText.trim();
    const rawStr = formValueText.trim();
    if (
      (rawStr.startsWith("{") && rawStr.endsWith("}")) ||
      (rawStr.startsWith("[") && rawStr.endsWith("]")) ||
      (rawStr.length >= 2 && rawStr.startsWith('"') && rawStr.endsWith('"'))
    ) {
      try {
        parsedValue = JSON.parse(rawStr);
      } catch {
        setFeedback({
          variant: "error",
          title: "JSON 格式不合法",
          message: "请输入正确的 JSON 语法结构",
        });
        return;
      }
    } else if (rawStr === "true") {
      parsedValue = true;
    } else if (rawStr === "false") {
      parsedValue = false;
    } else if (
      rawStr !== "" &&
      rawStr.length <= 15 &&
      STRICT_JSON_NUMBER_RE.test(rawStr)
    ) {
      parsedValue = Number(rawStr);
    }

    setIsSaving(true);
    try {
      if (isCreating) {
        await settingsService.createSetting({
          key: cleanKey,
          value: parsedValue,
          description: formDesc.trim() || undefined,
          is_active: formIsActive,
        });
        setFeedback({
          variant: "success",
          title: "配置创建成功",
          message: `新配置项 [${cleanKey}] 已新增并热生效！`,
        });
      } else {
        await settingsService.updateSetting(editingKey, {
          new_key: cleanKey,
          value: parsedValue,
          description: formDesc.trim() || undefined,
          is_active: formIsActive,
        });
        setFeedback({
          variant: "success",
          title: "配置更新成功",
          message: `配置项 [${cleanKey}] 已热生效！`,
        });
      }

      setIsModalOpen(false);
      fetchSettings();
    } catch (err: unknown) {
      setFeedback({
        variant: "error",
        title: isCreating ? "新增配置失败" : "更新配置失败",
        message: getErrorMessage(err, "请求异常"),
      });
    } finally {
      setIsSaving(false);
    }
  };

  return (
    <>
      <PageMeta title="参数配置 | 小灵" description="系统全局运行参数热配置" />

      <div className="space-y-5">
        <div className="rounded-2xl border border-gray-200 bg-white p-5 lg:p-6 dark:border-gray-800 dark:bg-white/[0.03]">
          <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3 mb-4">
            <div>
              <h3 className="text-[15px] font-semibold text-gray-800 dark:text-white">
                全局参数表
              </h3>
            </div>

            <div className="flex items-center gap-3">
              <div className="relative w-48 sm:w-60">
                <span className="absolute inset-y-0 left-0 flex items-center pl-2.5 pointer-events-none text-gray-400">
                  <SearchIcon className="w-3.5 h-3.5" />
                </span>
                <input
                  type="text"
                  placeholder="搜索配置键或描述..."
                  value={searchKeyword}
                  onChange={(e) => {
                    setSearchKeyword(e.target.value);
                    setPage(1);
                  }}
                  className="w-full pl-8 pr-3 py-1.5 text-[12.5px] rounded-lg border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800 text-gray-800 dark:text-gray-200 placeholder-gray-400 focus:outline-none focus:border-brand-500"
                />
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

          {loading ? (
            <div className="flex justify-center py-8">
              <SpinnerTwo />
            </div>
          ) : (
            <>
              <TableContainer>
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableCell isHeader className="text-[13px]">配置键</TableCell>
                      <TableCell isHeader className="text-[13px]">配置值</TableCell>
                      <TableCell isHeader className="text-[13px]">配置说明</TableCell>
                      <TableCell isHeader className="text-[13px]">状态</TableCell>
                      <TableCell isHeader className="text-[13px]">更新时间</TableCell>
                      <TableCell isHeader className="text-[13px]">操作</TableCell>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {settings.length === 0 ? (
                      <TableRow>
                        <TableCell colSpan={6} className="text-center py-8 text-[13px] text-gray-400">
                          {forbidden
                            ? "当前角色无权查看该模块数据"
                            : searchKeyword
                              ? "未搜索到匹配的配置项"
                              : "暂无系统配置项"}
                        </TableCell>
                      </TableRow>
                    ) : (
                      settings.map((item) => (
                        <TableRow key={item.key}>
                          <TableCell>
                            {item.key}
                          </TableCell>
                          <TableCell className="max-w-md">
                            <pre className="font-mono text-[13px] bg-gray-50 dark:bg-gray-800/60 p-2 rounded-lg text-gray-800 dark:text-gray-100 max-h-24 overflow-y-auto whitespace-pre-wrap">
                              {typeof item.value === "object"
                                ? JSON.stringify(item.value, null, 2)
                                : String(item.value)}
                            </pre>
                          </TableCell>
                          <TableCell tone="muted" className="max-w-xs">
                            {item.description || "-"}
                          </TableCell>
                          <TableCell>
                            <Badge color={item.is_active !== false ? "success" : "light"}>
                              {item.is_active !== false ? "正常" : "停用"}
                            </Badge>
                          </TableCell>
                          <TableCell tone="muted" tabular className="whitespace-nowrap">
                            {formatDateTime(item.updated_at)}
                          </TableCell>
                          <TableCell className="whitespace-nowrap">
                            <div className="inline-flex items-center gap-1.5">
                              <TableActionButton
                                tone="primary"
                                title="编辑配置项"
                                onClick={() => handleOpenEdit(item)}
                              >
                                编辑
                              </TableActionButton>
                              <TableActionButton
                                tone="danger"
                                title="删除配置项"
                                onClick={() => handleOpenDelete(item)}
                              >
                                删除
                              </TableActionButton>
                            </div>
                          </TableCell>
                        </TableRow>
                      ))
                    )}
                  </TableBody>
                </Table>
              </TableContainer>
              <Pagination
                total={totalSettings}
                page={page}
                pageSize={pageSize}
                onPageChange={setPage}
                onPageSizeChange={(s) => {
                  setPageSize(s);
                  setPage(1);
                }}
              />
            </>
          )}
        </div>
      </div>

      {/* Create / Edit Modal */}
      <Modal
        isOpen={isModalOpen}
        onClose={() => !isSaving && setIsModalOpen(false)}
        className="max-w-lg p-6"
      >
        <div className="space-y-4">
          <h3 className="text-[15px] font-semibold text-gray-800 dark:text-white">
            {isCreating ? "新增系统配置项" : "修改系统配置项"}
          </h3>

          <form onSubmit={handleSaveSubmit} className="space-y-4 pt-1">
            <div>
              <Label>配置键 *</Label>
              <Input
                value={formKey}
                onChange={(e) => setFormKey(e.target.value)}
                placeholder="例如: device.default_agent_code 或 ota.version"
                required
              />
            </div>

            <div>
              <Label>配置值 (支持 JSON、数字、布尔或普通文本) *</Label>
              <TextArea
                rows={5}
                value={formValueText}
                onChange={(v) => setFormValueText(v)}
                placeholder='例如: "default-local" 或 {"enabled": true, "timeout": 30}'
              />
            </div>

            <div>
              <Label>配置用途说明</Label>
              <Input
                value={formDesc}
                onChange={(e) => setFormDesc(e.target.value)}
                placeholder="说明该参数对系统的控制影响与业务含义"
              />
            </div>

            <div>
              <Label>配置状态</Label>
              <div className="flex items-center gap-6 pt-1.5">
                <label className="inline-flex items-center gap-2 cursor-pointer">
                  <input
                    type="radio"
                    name="form_is_active"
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
                    name="form_is_active"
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

            <div className="flex justify-end gap-3 pt-3">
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

      {/* Delete Confirmation Modal */}
      <ConfirmModal
        isOpen={isDeleteModalOpen}
        onClose={() => setIsDeleteModalOpen(false)}
        onConfirm={handleConfirmDelete}
        title="确认删除系统配置项？"
        loading={isDeleting}
        loadingText="正在删除..."
        description={
          <>
            您即将删除配置键{" "}
            <span className="font-mono font-bold text-red-500">
              {deletingSetting?.key}
            </span>
            。删除后该参数将被永久清除，依赖该项的模块将失去对应动态配置。
          </>
        }
      />
    </>
  );
}
