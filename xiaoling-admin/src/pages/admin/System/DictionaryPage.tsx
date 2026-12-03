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
import Pagination from "../../../components/ui/pagination/Pagination";
import Badge from "../../../components/ui/badge/Badge";
import TableActionButton from "../../../components/ui/button/TableActionButton";
import SpinnerTwo from "../../../components/ui/spinner/SpinnerTwo";
import { dictService, DictItem } from "../../../services/dictService";
import { ApiError, getErrorMessage } from "../../../services/apiClient";
import { useDebouncedValue } from "../../../hooks/useDebouncedValue";
import { useFeedback } from "../../../hooks/useFeedback";
import { SearchIcon } from "../../../icons";
import { formatDateTime } from "../../../utils/date";

export default function DictionaryPage() {
  const [loading, setLoading] = useState(true);
  const [items, setItems] = useState<DictItem[]>([]);
  const [totalItems, setTotalItems] = useState(0);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const [searchKeyword, setSearchKeyword] = useState("");
  const debouncedSearchKeyword = useDebouncedValue(searchKeyword, 300);
  const [forbidden, setForbidden] = useState(false);

  // 新增 / 编辑 Modal 状态
  const [isModalOpen, setIsModalOpen] = useState(false);
  const [isCreating, setIsCreating] = useState(false);
  const [editingItem, setEditingItem] = useState<DictItem | null>(null);
  const [formDictType, setFormDictType] = useState("");
  const [formItemCode, setFormItemCode] = useState("");
  const [formIsActive, setFormIsActive] = useState(true);
  const [isSaving, setIsSaving] = useState(false);

  // 删除 Modal 状态
  const [isDeleteModalOpen, setIsDeleteModalOpen] = useState(false);
  const [deletingItem, setDeletingItem] = useState<DictItem | null>(null);
  const [isDeleting, setIsDeleting] = useState(false);

  const [, setFeedback] = useFeedback();

  const fetchItems = useCallback(async () => {
    setLoading(true);
    setForbidden(false);
    try {
      const res = await dictService.listDictItems({
        activeOnly: false,
        search: debouncedSearchKeyword,
        page,
        size: pageSize,
      });
      setItems(res.items || []);
      setTotalItems(res.total || 0);
    } catch (err: unknown) {
      if (err instanceof ApiError && err.code === 403) {
        setForbidden(true);
      }
      setFeedback({
        variant: "error",
        title: "加载数据字典失败",
        message: getErrorMessage(err, "请求异常"),
      });
    } finally {
      setLoading(false);
    }
  }, [debouncedSearchKeyword, page, pageSize, setFeedback]);

  useEffect(() => {
    fetchItems();
  }, [fetchItems]);

  const handleOpenCreate = () => {
    setIsCreating(true);
    setEditingItem(null);
    setFormDictType("");
    setFormItemCode("");
    setFormIsActive(true);
    setIsModalOpen(true);
  };

  const handleOpenEdit = (item: DictItem) => {
    setIsCreating(false);
    setEditingItem(item);
    setFormDictType(item.dict_type);
    setFormItemCode(item.item_code);
    setFormIsActive(item.is_active);
    setIsModalOpen(true);
  };

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    if (isSaving) return;
    if (!formDictType.trim() || !formItemCode.trim()) {
      setFeedback({
        variant: "error",
        title: "表单校验未通过",
        message: "字典键与字典值均为必填项",
      });
      return;
    }

    setIsSaving(true);
    try {
      if (isCreating) {
        await dictService.createDictItem({
          dict_type: formDictType.trim(),
          item_code: formItemCode.trim(),
          is_active: formIsActive,
        });
        setFeedback({
          variant: "success",
          title: "新建字典项成功",
          message: `已成功创建字典项: ${formDictType} -> ${formItemCode}`,
        });
      } else if (editingItem) {
        await dictService.updateDictItem(editingItem.id, {
          item_code: formItemCode.trim(),
          is_active: formIsActive,
        });
        setFeedback({
          variant: "success",
          title: "更新字典项成功",
          message: `已成功更新字典项: ${editingItem.dict_type} -> ${formItemCode.trim()}`,
        });
      }
      setIsModalOpen(false);
      await fetchItems();
    } catch (err: unknown) {
      setFeedback({
        variant: "error",
        title: isCreating ? "新建字典项失败" : "更新字典项失败",
        message: getErrorMessage(err, "请求异常"),
      });
    } finally {
      setIsSaving(false);
    }
  };

  const handleOpenDelete = (item: DictItem) => {
    setDeletingItem(item);
    setIsDeleteModalOpen(true);
  };

  const handleConfirmDelete = async () => {
    if (!deletingItem || isDeleting) return;
    setIsDeleting(true);
    try {
      await dictService.deleteDictItem(deletingItem.id);
      setFeedback({
        variant: "success",
        title: "删除字典项成功",
        message: `已成功删除字典项: ${deletingItem.dict_type} -> ${deletingItem.item_code}`,
      });
      setIsDeleteModalOpen(false);
      await fetchItems();
    } catch (err: unknown) {
      setFeedback({
        variant: "error",
        title: "删除字典项失败",
        message: getErrorMessage(err, "请求异常"),
      });
    } finally {
      setIsDeleting(false);
    }
  };

  return (
    <>
      <PageMeta title="数据字典管理 | 小灵" description="系统通用下拉数据字典与枚举治理" />

      <div className="space-y-6">
        <div className="rounded-2xl border border-gray-200 bg-white p-5 lg:p-6 dark:border-gray-800 dark:bg-white/[0.03]">
          {/* Header Controls */}
          <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 mb-6">
            <div>
              <h3 className="text-[15px] font-semibold text-gray-800 dark:text-white">
                数据字典表
              </h3>
            </div>

            <div className="flex flex-wrap items-center gap-3">
              <div className="relative w-48 sm:w-60">
                <SearchIcon className="absolute left-2.5 top-1/2 -translate-y-1/2 w-3.5 h-3.5 text-gray-400" />
                <input
                  type="text"
                  placeholder="搜索字典键或字典值..."
                  value={searchKeyword}
                  onChange={(e) => {
                    setSearchKeyword(e.target.value);
                    setPage(1);
                  }}
                  className="w-full pl-8 pr-3 py-1.5 text-[12.5px] rounded-lg border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800 text-gray-800 dark:text-gray-200 placeholder:text-gray-400 focus:outline-none focus:border-brand-500"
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

          {/* 表格 */}
          {loading ? (
            <div className="flex justify-center py-12">
              <SpinnerTwo />
            </div>
          ) : items.length === 0 ? (
            <div className="text-center py-12 text-[13px] text-gray-400 border border-dashed border-gray-200 dark:border-gray-800 rounded-xl">
              {forbidden
                ? "当前角色无权查看该模块数据"
                : searchKeyword
                  ? "未搜索到匹配的字典项"
                  : "暂无数据字典项"}
            </div>
          ) : (
            <>
              <TableContainer>
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableCell isHeader>字典键</TableCell>
                      <TableCell isHeader>字典值</TableCell>
                      <TableCell isHeader>状态</TableCell>
                      <TableCell isHeader>创建时间</TableCell>
                      <TableCell isHeader>更新时间</TableCell>
                      <TableCell isHeader>操作</TableCell>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {items.map((item) => (
                      <TableRow key={item.id}>
                        <TableCell>
                          {item.dict_type}
                        </TableCell>
                        <TableCell>
                          {item.item_code}
                        </TableCell>
                        <TableCell>
                          <Badge color={item.is_active ? "success" : "light"}>
                            {item.is_active ? "正常" : "停用"}
                          </Badge>
                        </TableCell>
                        <TableCell tone="muted" tabular className="whitespace-nowrap">
                          {formatDateTime(item.created_at)}
                        </TableCell>
                        <TableCell tone="muted" tabular className="whitespace-nowrap">
                          {item.updated_at ? formatDateTime(item.updated_at) : "-"}
                        </TableCell>
                        <TableCell className="whitespace-nowrap">
                          <div className="inline-flex items-center gap-1.5">
                            <TableActionButton
                              tone="primary"
                              onClick={() => handleOpenEdit(item)}
                              title="编辑"
                            >
                              编辑
                            </TableActionButton>
                            <TableActionButton
                              tone="danger"
                              onClick={() => handleOpenDelete(item)}
                              title="删除"
                            >
                              删除
                            </TableActionButton>
                          </div>
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </TableContainer>
              <Pagination
                total={totalItems}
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

      {/* 新增 / 编辑 Modal */}
      <Modal
        isOpen={isModalOpen}
        onClose={() => !isSaving && setIsModalOpen(false)}
        className="max-w-md p-6"
      >
        <div className="space-y-4">
          <div className="border-b border-gray-100 dark:border-gray-800 pb-3">
            <h3 className="text-[15px] font-semibold text-gray-800 dark:text-white">
              {isCreating ? "新增数据字典项" : "修改数据字典项"}
            </h3>
          </div>

          <form onSubmit={handleSave} className="space-y-4">
            <div>
              <Label className="text-[12.5px]">字典键 <span className="text-red-500">*</span></Label>
              {isCreating ? (
                <Input
                  value={formDictType}
                  onChange={(e) => setFormDictType(e.target.value)}
                  placeholder="如: ai_provider_brand, ai_model_type, ai_llm_protocol"
                  className="text-[13px]"
                  required
                />
              ) : (
                <Input
                  value={formDictType}
                  disabled
                  className="text-[13px] bg-gray-50 dark:bg-gray-800/50 cursor-not-allowed text-gray-500"
                />
              )}
            </div>

            <div>
              <Label className="text-[12.5px]">字典值 <span className="text-red-500">*</span></Label>
              <Input
                value={formItemCode}
                onChange={(e) => setFormItemCode(e.target.value)}
                placeholder="如: OpenAI, DeepSeek, asr, llm..."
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
                    name="dict_is_active"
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
                    name="dict_is_active"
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

            <div className="flex justify-end gap-3 pt-3 border-t border-gray-100 dark:border-gray-800">
              <Button
                variant="outline"
                type="button"
                onClick={() => setIsModalOpen(false)}
                disabled={isSaving}
                className="text-[13px] cursor-pointer"
              >
                取消
              </Button>
              <Button
                type="submit"
                disabled={isSaving}
                className="bg-brand-500 hover:bg-brand-600 text-white text-[13px] cursor-pointer"
              >
                {isSaving ? "正在保存..." : "保存"}
              </Button>
            </div>
          </form>
        </div>
      </Modal>

      {/* 删除确认 Modal */}
      <ConfirmModal
        isOpen={isDeleteModalOpen}
        onClose={() => setIsDeleteModalOpen(false)}
        onConfirm={handleConfirmDelete}
        title="确认删除数据字典项？"
        loading={isDeleting}
        loadingText="正在删除..."
        description={
          <>
            您即将删除字典项{" "}
            <span className="font-mono font-bold text-red-500">
              {deletingItem?.dict_type} : {deletingItem?.item_code}
            </span>
            。删除后引用的实体字段将安全置空或回退默认值。
          </>
        }
      />
    </>
  );
}
