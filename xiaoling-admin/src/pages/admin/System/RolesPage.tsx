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
import Label from "../../../components/form/Label";
import Badge from "../../../components/ui/badge/Badge";
import ActionBadge from "../../../components/ui/badge/ActionBadge";
import TableActionButton from "../../../components/ui/button/TableActionButton";
import Pagination from "../../../components/ui/pagination/Pagination";
import SpinnerTwo from "../../../components/ui/spinner/SpinnerTwo";
import {
  rbacService,
  RoleItem,
  ApiEndpointItem,
  RoleAssignedUserItem,
} from "../../../services/rbacService";
import ApiTransfer from "../../../components/ui/transfer/ApiTransfer";
import UserTransfer from "../../../components/ui/transfer/UserTransfer";
import { ApiError, getErrorMessage } from "../../../services/apiClient";
import { useDebouncedValue } from "../../../hooks/useDebouncedValue";
import { useFeedback } from "../../../hooks/useFeedback";
import { formatDateTime } from "../../../utils/date";

export default function RolesPage() {
  const [loading, setLoading] = useState(true);
  const [roles, setRoles] = useState<RoleItem[]>([]);
  const [totalRoles, setTotalRoles] = useState(0);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const [allEndpoints, setAllEndpoints] = useState<ApiEndpointItem[]>([]);
  const [searchKeyword, setSearchKeyword] = useState("");
  const debouncedSearchKeyword = useDebouncedValue(searchKeyword, 300);
  const [forbidden, setForbidden] = useState(false);

  const [, setFeedback] = useFeedback();

  // Create Modal State
  const [isCreateModalOpen, setIsCreateModalOpen] = useState(false);
  const [createCode, setCreateCode] = useState("");
  const [createName, setCreateName] = useState("");
  const [createDesc, setCreateDesc] = useState("");
  const [createEndpointIds, setCreateEndpointIds] = useState<string[]>([]);
  const [isCreating, setIsCreating] = useState(false);

  // Edit Role Metadata Modal State (name & description only)
  const [isEditModalOpen, setIsEditModalOpen] = useState(false);
  const [editingRole, setEditingRole] = useState<RoleItem | null>(null);
  const [editName, setEditName] = useState("");
  const [editDesc, setEditDesc] = useState("");
  const [isUpdating, setIsUpdating] = useState(false);

  // Manage Role API Permissions Modal (Transfer)
  const [editingPermsRole, setEditingPermsRole] = useState<RoleItem | null>(null);
  const [permSelectedIds, setPermSelectedIds] = useState<string[]>([]);
  const [isSavingPerms, setIsSavingPerms] = useState(false);

  // View / Manage Role Users Modal (Transfer)
  const [viewingUsersRole, setViewingUsersRole] = useState<RoleItem | null>(null);
  const [roleAllUsers, setRoleAllUsers] = useState<RoleAssignedUserItem[]>([]);
  const [roleSelectedUserIds, setRoleSelectedUserIds] = useState<string[]>([]);
  const [loadingUsers, setLoadingUsers] = useState(false);
  const [isSavingUsers, setIsSavingUsers] = useState(false);

  // Delete Confirmation Modal
  const [deletingRoleCode, setDeletingRoleCode] = useState<string | null>(null);
  const [isDeleting, setIsDeleting] = useState(false);

  const [loadingEndpoints, setLoadingEndpoints] = useState(true);
  const [endpointsLoadError, setEndpointsLoadError] = useState<string | null>(null);

  const fetchEndpoints = useCallback(async () => {
    setLoadingEndpoints(true);
    setEndpointsLoadError(null);
    try {
      const epRes = await rbacService.listEndpoints(1, 500);
      setAllEndpoints(epRes.items || []);
    } catch (err: unknown) {
      const msg = getErrorMessage(err, "无法加载受控 API 端点列表");
      setEndpointsLoadError(msg);
      setFeedback({
        variant: "error",
        title: "受控接口字典加载失败",
        message: `${msg}（为防止误清空角色权限，角色策略保存已锁定）`,
      });
    } finally {
      setLoadingEndpoints(false);
    }
  }, [setFeedback]);

  const fetchData = useCallback(async () => {
    setLoading(true);
    setForbidden(false);
    try {
      const rolesRes = await rbacService.listRoles(
        page,
        pageSize,
        debouncedSearchKeyword,
      );
      setRoles(rolesRes.items || []);
      setTotalRoles(rolesRes.total || 0);
    } catch (err: unknown) {
      if (err instanceof ApiError && err.code === 403) {
        setForbidden(true);
      }
      setFeedback({
        variant: "error",
        title: "数据加载失败",
        message: getErrorMessage(err, "未能成功获取角色与接口权限列表"),
      });
    } finally {
      setLoading(false);
    }
  }, [page, pageSize, debouncedSearchKeyword, setFeedback]);

  useEffect(() => {
    fetchEndpoints();
  }, [fetchEndpoints]);

  useEffect(() => {
    fetchData();
  }, [fetchData]);

  const endpointById = useMemo(
    () => new Map<string, ApiEndpointItem>(allEndpoints.map((ep) => [ep.id, ep])),
    [allEndpoints],
  );

  const resolveRoleEndpointIds = useCallback(
    (role: RoleItem): string[] => {
      const ids = (role.permissions || [])
        .map((perm) => perm.id || "")
        .filter((id) => Boolean(id) && endpointById.has(id));
      return Array.from(new Set(ids));
    },
    [endpointById],
  );

  const handleOpenCreateModal = () => {
    setCreateCode("");
    setCreateName("");
    setCreateDesc("");
    setCreateEndpointIds([]);
    setFeedback(null);
    setIsCreateModalOpen(true);
  };

  const handleCreateSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (isCreating) return;
    if (loadingEndpoints || endpointsLoadError) {
      setFeedback({
        variant: "error",
        title: "受控接口清单尚未就绪",
        message: endpointsLoadError || "正在加载受控 API 端点清单，请稍候重试",
      });
      return;
    }
    if (!createCode.trim() || !createName.trim()) {
      setFeedback({
        variant: "error",
        title: "参数不完整",
        message: "角色英文编码与角色中文名称均为必填项",
      });
      return;
    }

    setIsCreating(true);
    try {
      await rbacService.createRole({
        role_code: createCode.trim(),
        role_name: createName.trim(),
        description: createDesc.trim(),
        endpoint_ids: createEndpointIds,
      });

      setIsCreateModalOpen(false);
      setFeedback({
        variant: "success",
        title: "角色创建成功",
        message: `角色 [${createName}] 已创建，并授权 ${createEndpointIds.length} 个 API 策略生效！`,
      });
      fetchData();
    } catch (err: unknown) {
      setFeedback({
        variant: "error",
        title: "创建角色失败",
        message: getErrorMessage(err, "未能创建该角色，请检查编码是否已存在"),
      });
    } finally {
      setIsCreating(false);
    }
  };

  const isBuiltinAdminRole = (role: RoleItem) =>
    Boolean(role.is_system && role.role_code === "admin");

  const handleOpenEditModal = (role: RoleItem) => {
    if (isBuiltinAdminRole(role)) return;
    setEditingRole(role);
    setEditName(role.role_name);
    setEditDesc(role.description || "");
    setFeedback(null);
    setIsEditModalOpen(true);
  };

  const handleEditSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!editingRole || isUpdating) return;
    if (isBuiltinAdminRole(editingRole)) return;
    if (!editName.trim()) {
      setFeedback({
        variant: "error",
        title: "参数不完整",
        message: "角色中文名称不能为空",
      });
      return;
    }

    setIsUpdating(true);
    try {
      await rbacService.updateRole(editingRole.role_code, {
        role_name: editName.trim(),
        description: editDesc.trim(),
      });

      setIsEditModalOpen(false);
      setFeedback({
        variant: "success",
        title: "角色修改成功",
        message: `角色 [${editingRole.role_code}] 基本信息已更新`,
      });
      fetchData();
    } catch (err: unknown) {
      setFeedback({
        variant: "error",
        title: "修改失败",
        message: getErrorMessage(err, "未能更新该角色信息"),
      });
    } finally {
      setIsUpdating(false);
    }
  };

  const handleOpenPermissionsModal = (role: RoleItem) => {
    if (isBuiltinAdminRole(role)) return;
    setEditingPermsRole(role);
    setPermSelectedIds(resolveRoleEndpointIds(role));
    setFeedback(null);
  };

  const handleRetryEndpointsInPermsModal = async () => {
    await fetchEndpoints();
  };

  useEffect(() => {
    if (editingPermsRole && !loadingEndpoints && !endpointsLoadError) {
      setPermSelectedIds(resolveRoleEndpointIds(editingPermsRole));
    }
  }, [editingPermsRole, loadingEndpoints, endpointsLoadError, resolveRoleEndpointIds]);

  const handleSaveRolePermissions = async () => {
    if (!editingPermsRole || isSavingPerms) return;
    if (isBuiltinAdminRole(editingPermsRole)) return;
    if (loadingEndpoints || endpointsLoadError) {
      setFeedback({
        variant: "error",
        title: "禁止在接口字典异常时保存",
        message: endpointsLoadError || "受控 API 端点清单尚未就绪，已阻止覆盖角色权限",
      });
      return;
    }

    setIsSavingPerms(true);
    try {
      await rbacService.updateRole(editingPermsRole.role_code, {
        endpoint_ids: permSelectedIds,
      });
      setEditingPermsRole(null);
      setFeedback({
        variant: "success",
        title: "保存成功",
        message: `角色 [${editingPermsRole.role_code}] 的授权接口已更新（当前共 ${permSelectedIds.length} 个 API）`,
      });
      fetchData();
    } catch (err: unknown) {
      setFeedback({
        variant: "error",
        title: "保存失败",
        message: getErrorMessage(err, "未能更新该角色的授权接口"),
      });
    } finally {
      setIsSavingPerms(false);
    }
  };

  const handleOpenUsersModal = async (role: RoleItem) => {
    setViewingUsersRole(role);
    setRoleAllUsers([]);
    setRoleSelectedUserIds([]);
    setLoadingUsers(true);
    try {
      const res = await rbacService.listRoleUsers(role.role_code);
      setRoleAllUsers(res.users || []);
      setRoleSelectedUserIds(res.assigned_user_ids || []);
    } catch (err: unknown) {
      setFeedback({
        variant: "error",
        title: "加载失败",
        message: getErrorMessage(err, "无法加载角色关联用户列表"),
      });
    } finally {
      setLoadingUsers(false);
    }
  };

  const handleSaveRoleUsers = async () => {
    if (!viewingUsersRole || isSavingUsers) return;
    setIsSavingUsers(true);
    try {
      const res = await rbacService.updateRoleUsers(
        viewingUsersRole.role_code,
        roleSelectedUserIds,
      );
      setRoles((prev) =>
        prev.map((r) =>
          r.role_code === viewingUsersRole.role_code
            ? { ...r, user_count: res.user_count }
            : r,
        ),
      );
      setFeedback({
        variant: "success",
        title: "保存成功",
        message: `角色 [${viewingUsersRole.role_code}] 的关联用户已更新（当前共 ${res.user_count} 人）`,
      });
      setViewingUsersRole(null);
    } catch (err: unknown) {
      setFeedback({
        variant: "error",
        title: "保存失败",
        message: getErrorMessage(err, "未能保存该角色的关联用户"),
      });
    } finally {
      setIsSavingUsers(false);
    }
  };

  const handleConfirmDelete = async () => {
    if (!deletingRoleCode || isDeleting) return;
    setIsDeleting(true);
    try {
      await rbacService.deleteRole(deletingRoleCode);
      setFeedback({
        variant: "success",
        title: "删除成功",
        message: `自定义角色 [${deletingRoleCode}] 及其关联策略已彻底移除`,
      });
      setDeletingRoleCode(null);
      fetchData();
    } catch (err: unknown) {
      setFeedback({
        variant: "error",
        title: "删除失败",
        message: getErrorMessage(err, "未能删除角色，系统内置核心角色不可删除"),
      });
    } finally {
      setIsDeleting(false);
    }
  };

  return (
    <>
      <PageMeta
        title="角色管理 | 小灵"
        description="管理系统角色、增删改查角色元数据并穿梭分配受控 API 路由"
      />

      <div className="space-y-6">
        <div className="rounded-2xl border border-gray-200 bg-white p-5 lg:p-6 dark:border-gray-800 dark:bg-white/[0.03]">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 mb-5">
            <div>
              <div className="flex items-center gap-2">
                <span className="w-2 h-2 rounded-full bg-brand-500 animate-pulse" />
                <h3 className="text-[15px] font-semibold text-gray-800 dark:text-white">
                  角色管理
                </h3>
              </div>
            </div>

            <div className="flex items-center gap-3">
              <input
                type="text"
                placeholder="搜索角色编码 / 中文名称..."
                value={searchKeyword}
                onChange={(e) => {
                  setSearchKeyword(e.target.value);
                  setPage(1);
                }}
                className="w-56 px-3 py-1.5 text-[12.5px] rounded-lg border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800 text-gray-800 dark:text-gray-200 placeholder:text-gray-400 focus:outline-none focus:border-brand-500 transition"
              />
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
            <div className="flex justify-center py-12">
              <SpinnerTwo />
            </div>
          ) : roles.length === 0 ? (
            <div className="text-center py-10 text-[13px] text-gray-400 border border-dashed border-gray-200 dark:border-gray-800 rounded-xl">
              {forbidden
                ? "当前角色无权查看该模块数据。"
                : searchKeyword
                  ? "未搜索到匹配的角色。"
                  : "暂无系统角色，请点击上方按钮新建。"}
            </div>
          ) : (
            <>
              <TableContainer>
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableCell isHeader>角色代码</TableCell>
                      <TableCell isHeader>角色名称</TableCell>
                      <TableCell isHeader>角色类型</TableCell>
                      <TableCell isHeader>描述</TableCell>
                      <TableCell isHeader>更新时间</TableCell>
                      <TableCell isHeader>授权接口</TableCell>
                      <TableCell isHeader>关联用户</TableCell>
                      <TableCell isHeader>操作</TableCell>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {roles.map((role) => {
                      const perms = role.permissions || [];
                      const permCount = perms.length;
                      const userCount = role.user_count ?? 0;
                      const isBuiltinAdmin = isBuiltinAdminRole(role);

                      return (
                        <TableRow key={role.role_code}>
                          <TableCell className="whitespace-nowrap">
                            {role.role_code}
                          </TableCell>

                          <TableCell>
                            {role.role_name}
                          </TableCell>

                          <TableCell>
                            <Badge color={role.is_system ? "success" : "light"}>
                              {role.is_system ? "内置角色" : "自定义角色"}
                            </Badge>
                          </TableCell>

                          <TableCell tone="muted" className="max-w-xs truncate">
                            {role.description || "-"}
                          </TableCell>

                          <TableCell tone="muted" tabular className="whitespace-nowrap">
                            {formatDateTime(role.updated_at)}
                          </TableCell>

                          <TableCell>
                            {isBuiltinAdmin ? (
                              <Badge color="primary">全部接口 (/*)</Badge>
                            ) : (
                              <ActionBadge
                                active={permCount > 0}
                                onClick={() => handleOpenPermissionsModal(role)}
                                title="点击分配或调整授权 API 接口"
                              >
                                {`${permCount} 个 API`}
                              </ActionBadge>
                            )}
                          </TableCell>

                          <TableCell>
                            <ActionBadge
                              active={userCount > 0}
                              onClick={() => handleOpenUsersModal(role)}
                              title="点击查看并管理该角色的关联用户"
                            >
                              {userCount} 个用户
                            </ActionBadge>
                          </TableCell>

                          <TableCell className="whitespace-nowrap">
                            {isBuiltinAdmin ? (
                              <span className="text-gray-400 dark:text-gray-500">-</span>
                            ) : (
                              <div className="inline-flex items-center gap-1.5">
                                <TableActionButton
                                  tone="primary"
                                  onClick={() => handleOpenEditModal(role)}
                                  title="编辑角色基础信息"
                                >
                                  编辑
                                </TableActionButton>

                                {!role.is_system && (
                                  <TableActionButton
                                    tone="danger"
                                    onClick={() => setDeletingRoleCode(role.role_code)}
                                    title="删除自定义角色"
                                  >
                                    删除
                                  </TableActionButton>
                                )}
                              </div>
                            )}
                          </TableCell>
                        </TableRow>
                      );
                    })}
                  </TableBody>
                </Table>
              </TableContainer>
              <Pagination
                total={totalRoles}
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

      {/* ================= 模态框 1: 新建角色与权限分配 ================= */}
      <Modal
        isOpen={isCreateModalOpen}
        onClose={() => !isCreating && setIsCreateModalOpen(false)}
        className="max-w-4xl p-6"
      >
        <div className="space-y-4">
          <div>
            <h3 className="text-[15px] font-semibold text-gray-800 dark:text-white">
              新建角色
            </h3>
          </div>

          <form onSubmit={handleCreateSubmit} className="space-y-4 pt-1">
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <div>
                <Label>角色代码 *</Label>
                <Input
                  placeholder="例如: device_operator"
                  value={createCode}
                  onChange={(e) => setCreateCode(e.target.value)}
                  className="font-mono"
                />
              </div>

              <div>
                <Label>角色名称 *</Label>
                <Input
                  placeholder="例如: 硬件设备运维专员"
                  value={createName}
                  onChange={(e) => setCreateName(e.target.value)}
                />
              </div>
            </div>

            <div>
              <Label>描述</Label>
              <Input
                placeholder="例如: 负责配对审核与智能体调配，无系统参数删除权限"
                value={createDesc}
                onChange={(e) => setCreateDesc(e.target.value)}
              />
            </div>

            <div>
              <Label>授权接口 (已选 {createEndpointIds.length} 项)</Label>
              {endpointsLoadError ? (
                <div className="rounded-xl border border-red-200 bg-red-50/70 dark:border-red-900/50 dark:bg-red-950/20 px-4 py-3 text-[12.5px] text-red-600 dark:text-red-400 flex items-center justify-between gap-3">
                  <span>受控接口清单加载失败（{endpointsLoadError}），暂无法保存。</span>
                  <button
                    type="button"
                    onClick={fetchEndpoints}
                    className="px-2.5 py-1 rounded-lg bg-white dark:bg-gray-800 border border-red-200 dark:border-red-800 text-[12px] font-medium shrink-0 cursor-pointer"
                  >
                    重试加载
                  </button>
                </div>
              ) : (
                <ApiTransfer
                  allEndpoints={allEndpoints}
                  selectedIds={createEndpointIds}
                  onChange={setCreateEndpointIds}
                />
              )}
            </div>

            <div className="flex justify-end gap-3 pt-3 border-t border-gray-100 dark:border-gray-800">
              <Button
                variant="outline"
                type="button"
                onClick={() => setIsCreateModalOpen(false)}
                disabled={isCreating}
              >
                取消
              </Button>
              <Button
                type="submit"
                disabled={isCreating || loadingEndpoints || Boolean(endpointsLoadError)}
                className="bg-brand-500 hover:bg-brand-600 text-white"
              >
                {isCreating ? "正在保存..." : "保存"}
              </Button>
            </div>
          </form>
        </div>
      </Modal>

      {/* ================= 模态框 2: 编辑角色基础信息 ================= */}
      <Modal
        isOpen={isEditModalOpen}
        onClose={() => !isUpdating && setIsEditModalOpen(false)}
        className="max-w-lg p-6"
      >
        <div className="space-y-4">
          <div>
            <h3 className="text-[15px] font-semibold text-gray-800 dark:text-white">
              编辑角色
            </h3>
          </div>

          <form onSubmit={handleEditSubmit} className="space-y-4 pt-1">
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <div>
                <Label>角色代码</Label>
                <Input
                  value={editingRole?.role_code || ""}
                  disabled
                  className="font-mono bg-gray-50 dark:bg-gray-800 text-gray-500 cursor-not-allowed"
                />
              </div>

              <div>
                <Label>角色名称 *</Label>
                <Input
                  placeholder="例如: 硬件设备运维专员"
                  value={editName}
                  onChange={(e) => setEditName(e.target.value)}
                />
              </div>
            </div>

            <div>
              <Label>描述</Label>
              <Input
                placeholder="例如: 负责硬件设备配对与通知下发管理"
                value={editDesc}
                onChange={(e) => setEditDesc(e.target.value)}
              />
            </div>

            <div className="flex justify-end gap-3 pt-3 border-t border-gray-100 dark:border-gray-800">
              <Button
                variant="outline"
                type="button"
                onClick={() => setIsEditModalOpen(false)}
                disabled={isUpdating}
              >
                取消
              </Button>
              <Button
                type="submit"
                disabled={isUpdating}
                className="bg-brand-500 hover:bg-brand-600 text-white"
              >
                {isUpdating ? "正在保存..." : "保存"}
              </Button>
            </div>
          </form>
        </div>
      </Modal>

      {/* ================= 模态框 3: 分配与调整角色授权接口（穿梭框） ================= */}
      <Modal
        isOpen={Boolean(editingPermsRole)}
        onClose={() => {
          if (isSavingPerms) return;
          setEditingPermsRole(null);
        }}
        className="max-w-4xl p-6"
      >
        <div className="space-y-4">
          <div>
            <h3 className="text-[16px] font-semibold text-gray-800 dark:text-white">
              {editingPermsRole?.role_name || editingPermsRole?.role_code}
            </h3>
          </div>

          <div>
            <Label className="mb-2">授权接口 (已选 {permSelectedIds.length} 项)</Label>
            {endpointsLoadError ? (
              <div className="rounded-xl border border-red-200 bg-red-50/70 dark:border-red-900/50 dark:bg-red-950/20 px-4 py-3 text-[12.5px] text-red-600 dark:text-red-400 flex items-center justify-between gap-3">
                <span>
                  受控接口清单加载失败（{endpointsLoadError}），为防止误清空该角色已有策略，已禁止保存。
                </span>
                <button
                  type="button"
                  onClick={handleRetryEndpointsInPermsModal}
                  className="px-2.5 py-1 rounded-lg bg-white dark:bg-gray-800 border border-red-200 dark:border-red-800 text-[12px] font-medium shrink-0 cursor-pointer"
                >
                  重试加载
                </button>
              </div>
            ) : loadingEndpoints ? (
              <div className="flex justify-center py-14 border border-gray-200 dark:border-gray-700 rounded-xl">
                <SpinnerTwo />
              </div>
            ) : (
              <ApiTransfer
                allEndpoints={allEndpoints}
                selectedIds={permSelectedIds}
                onChange={setPermSelectedIds}
              />
            )}
          </div>

          <div className="flex justify-end gap-3 pt-2 border-t border-gray-100 dark:border-gray-800">
            <Button
              variant="outline"
              type="button"
              disabled={isSavingPerms}
              onClick={() => setEditingPermsRole(null)}
            >
              取消
            </Button>
            <Button
              type="button"
              disabled={
                isSavingPerms || loadingEndpoints || Boolean(endpointsLoadError)
              }
              onClick={handleSaveRolePermissions}
              className="bg-brand-500 hover:bg-brand-600 text-white"
            >
              {isSavingPerms ? "正在保存..." : "保存"}
            </Button>
          </div>
        </div>
      </Modal>

      {/* ================= 模态框 4: 分配与移除角色关联用户（穿梭框） ================= */}
      <Modal
        isOpen={Boolean(viewingUsersRole)}
        onClose={() => {
          if (isSavingUsers) return;
          setViewingUsersRole(null);
        }}
        className="max-w-4xl p-6"
      >
        <div className="space-y-4">
          <div>
            <h3 className="text-[16px] font-semibold text-gray-800 dark:text-white">
              {viewingUsersRole?.role_name || viewingUsersRole?.role_code}
            </h3>
          </div>

          <div>
            <Label className="mb-2">关联用户</Label>
            {loadingUsers ? (
              <div className="flex justify-center py-14 border border-gray-200 dark:border-gray-700 rounded-xl">
                <SpinnerTwo />
              </div>
            ) : (
              <UserTransfer
                allUsers={roleAllUsers}
                selectedIds={roleSelectedUserIds}
                onChange={setRoleSelectedUserIds}
              />
            )}
          </div>

          <div className="flex justify-end gap-3 pt-2 border-t border-gray-100 dark:border-gray-800">
            <Button
              variant="outline"
              type="button"
              disabled={isSavingUsers}
              onClick={() => setViewingUsersRole(null)}
            >
              取消
            </Button>
            <Button
              type="button"
              disabled={loadingUsers || isSavingUsers}
              onClick={handleSaveRoleUsers}
              className="bg-brand-500 hover:bg-brand-600 text-white"
            >
              {isSavingUsers ? "正在保存..." : "保存"}
            </Button>
          </div>
        </div>
      </Modal>

      {/* ================= 模态框 5: 删除角色危险确认 ================= */}
      <ConfirmModal
        isOpen={Boolean(deletingRoleCode)}
        onClose={() => setDeletingRoleCode(null)}
        onConfirm={handleConfirmDelete}
        title="确定要删除该角色吗？"
        loading={isDeleting}
        loadingText="正在删除..."
        description={
          <>
            即将删除自定义角色{" "}
            <span className="font-mono font-bold text-red-500">
              [{deletingRoleCode}]
            </span>
            。删除后，该角色的所有 API 授权规则将立即从 Casbin 中抹除，被授予此角色的用户将失去相应权限。
          </>
        }
      />
    </>
  );
}
