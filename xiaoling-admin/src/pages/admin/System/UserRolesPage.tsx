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
import { Modal } from "../../../components/ui/modal";
import Input from "../../../components/form/input/InputField";
import Label from "../../../components/form/Label";
import Badge from "../../../components/ui/badge/Badge";
import ActionBadge from "../../../components/ui/badge/ActionBadge";
import TableActionButton from "../../../components/ui/button/TableActionButton";
import Pagination from "../../../components/ui/pagination/Pagination";
import SpinnerTwo from "../../../components/ui/spinner/SpinnerTwo";
import {
  rbacService,
  RoleNameItem,
  AdminUserItem,
} from "../../../services/rbacService";
import { authService, getStoredUser } from "../../../services/authService";
import { ApiError, getErrorMessage } from "../../../services/apiClient";
import { useDebouncedValue } from "../../../hooks/useDebouncedValue";
import { useFeedback } from "../../../hooks/useFeedback";
import { SearchIcon } from "../../../icons";
import { formatDateTime } from "../../../utils/date";
import RoleTransfer from "../../../components/ui/transfer/RoleTransfer";

export default function UserRolesPage() {
  const [loading, setLoading] = useState(true);
  const [users, setUsers] = useState<AdminUserItem[]>([]);
  const [totalUsers, setTotalUsers] = useState(0);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const [searchKeyword, setSearchKeyword] = useState("");
  const debouncedSearchKeyword = useDebouncedValue(searchKeyword, 300);
  const [statusFilter, setStatusFilter] = useState<string>("active");
  const [availableRoles, setAvailableRoles] = useState<RoleNameItem[]>([]);
  const [forbidden, setForbidden] = useState(false);

  const [, setFeedback] = useFeedback();

  // Create User Modal State
  const [isCreateModalOpen, setIsCreateModalOpen] = useState(false);
  const [createEmail, setCreateEmail] = useState("");
  const [createPassword, setCreatePassword] = useState("");
  const [createRoles, setCreateRoles] = useState<string[]>(["user"]);
  const [createStatus, setCreateStatus] = useState<string>("active");
  const [isCreating, setIsCreating] = useState(false);

  // Role Transfer Modal State
  const [roleModalUser, setRoleModalUser] = useState<AdminUserItem | null>(null);
  const [roleModalSelectedCodes, setRoleModalSelectedCodes] = useState<string[]>([]);
  const [isSavingRoles, setIsSavingRoles] = useState(false);

  // Status Toggle Confirmation Modal State (停用 / 启用)
  const [statusTargetUser, setStatusTargetUser] = useState<AdminUserItem | null>(null);
  const [isUpdatingStatus, setIsUpdatingStatus] = useState(false);

  // Change Password Modal State
  const [passwordTargetUser, setPasswordTargetUser] = useState<AdminUserItem | null>(null);
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [isSavingPassword, setIsSavingPassword] = useState(false);
  const [passwordLoginEnabled, setPasswordLoginEnabled] = useState(true);

  const currentAdminId = getStoredUser()?.id || "";
  const currentAdminEmail = authService.getCurrentUserEmail().toLowerCase();

  const fetchRoleNames = useCallback(async () => {
    try {
      const roleRes = await rbacService.listRoleNames();
      setAvailableRoles(roleRes.roles || []);
    } catch {
      // 由角色选择弹窗按需展示
    }
  }, []);

  const fetchUsers = useCallback(async () => {
    setLoading(true);
    setForbidden(false);
    try {
      const userRes = await rbacService.listUsers(
        page,
        pageSize,
        debouncedSearchKeyword,
        statusFilter || undefined,
      );
      setUsers(userRes.items || []);
      setTotalUsers(userRes.total || 0);
    } catch (err: unknown) {
      if (err instanceof ApiError && err.code === 403) {
        setForbidden(true);
      }
      setFeedback({
        variant: "error",
        title: "数据加载失败",
        message: getErrorMessage(err, "未能成功获取用户列表"),
      });
    } finally {
      setLoading(false);
    }
  }, [page, pageSize, debouncedSearchKeyword, statusFilter, setFeedback]);

  useEffect(() => {
    fetchRoleNames();
    authService
      .getAuthConfig()
      .then((cfg) => setPasswordLoginEnabled(cfg.password_enabled))
      .catch(() => {
        // 保持默认状态，不阻断用户列表查看
      });
  }, [fetchRoleNames]);

  useEffect(() => {
    fetchUsers();
  }, [fetchUsers]);

  const handleOpenCreateModal = () => {
    setCreateEmail("");
    setCreatePassword("");
    setCreateRoles(["user"]);
    setCreateStatus("active");
    setFeedback(null);
    setIsCreateModalOpen(true);
  };

  const handleCreateSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (isCreating) return;
    if (!createEmail.trim()) {
      setFeedback({ variant: "error", title: "邮箱不能为空", message: "请输入有效的登录邮箱" });
      return;
    }
    if (!createPassword || createPassword.length < 8 || createPassword.length > 64) {
      setFeedback({ variant: "error", title: "密码长度不合规", message: "密码长度需为 8~64 个字符" });
      return;
    }
    if (!(/[A-Za-z]/.test(createPassword) && /[0-9]/.test(createPassword))) {
      setFeedback({ variant: "error", title: "密码复杂度不足", message: "密码必须同时包含英文字母和数字" });
      return;
    }

    setIsCreating(true);
    try {
      await rbacService.createUser({
        email: createEmail.trim(),
        password: createPassword,
        roles: createRoles,
        status: createStatus,
      });

      setIsCreateModalOpen(false);
      setFeedback({
        variant: "success",
        title: "用户创建成功",
        message: `用户账号 [${createEmail.trim()}] 已创建，并赋予角色: [${createRoles.join(", ")}]`,
      });
      fetchUsers();
    } catch (err: unknown) {
      setFeedback({
        variant: "error",
        title: "创建用户失败",
        message: getErrorMessage(err, "未能创建用户"),
      });
    } finally {
      setIsCreating(false);
    }
  };

  const handleOpenRoleModal = (user: AdminUserItem) => {
    setRoleModalUser(user);
    setRoleModalSelectedCodes([...(user.roles || [])]);
  };

  const handleSaveUserRoles = async () => {
    if (!roleModalUser || isSavingRoles) return;
    setIsSavingRoles(true);
    try {
      await rbacService.updateUser(roleModalUser.id, {
        roles: roleModalSelectedCodes,
      });
      setRoleModalUser(null);
      setFeedback({
        variant: "success",
        title: "保存成功",
        message: `用户 [${roleModalUser.email}] 的角色已更新（当前共 ${roleModalSelectedCodes.length} 个）`,
      });
      fetchUsers();
    } catch (err: unknown) {
      setFeedback({
        variant: "error",
        title: "保存失败",
        message: getErrorMessage(err, "未能更新该用户的关联角色"),
      });
    } finally {
      setIsSavingRoles(false);
    }
  };

  const handleConfirmToggleStatus = async () => {
    if (!statusTargetUser || isUpdatingStatus) return;
    const nextStatus = statusTargetUser.status === "active" ? "disabled" : "active";
    const actionLabel = nextStatus === "disabled" ? "停用" : "启用";
    setIsUpdatingStatus(true);
    try {
      await rbacService.updateUser(statusTargetUser.id, { status: nextStatus });
      setStatusTargetUser(null);
      setFeedback({
        variant: "success",
        title: `${actionLabel}成功`,
        message: `用户 [${statusTargetUser.email}] 已${actionLabel}`,
      });
      fetchUsers();
    } catch (err: unknown) {
      setFeedback({
        variant: "error",
        title: `${actionLabel}失败`,
        message: getErrorMessage(err, `未能${actionLabel}该用户账号`),
      });
    } finally {
      setIsUpdatingStatus(false);
    }
  };

  const handleOpenPasswordModal = (user: AdminUserItem) => {
    setPasswordTargetUser(user);
    setNewPassword("");
    setConfirmPassword("");
  };

  const pwdHasMinLen = newPassword.length >= 8 && newPassword.length <= 64;
  const pwdHasLetterAndDigit = /[A-Za-z]/.test(newPassword) && /[0-9]/.test(newPassword);
  const pwdMatches = newPassword.length > 0 && newPassword === confirmPassword;
  const canSubmitPassword = pwdHasMinLen && pwdHasLetterAndDigit && pwdMatches && !isSavingPassword;

  const handlePasswordSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!passwordTargetUser || !canSubmitPassword || isSavingPassword) return;
    setIsSavingPassword(true);
    try {
      await rbacService.updateUser(passwordTargetUser.id, {
        password: newPassword,
      });
      setPasswordTargetUser(null);
      setFeedback({
        variant: "success",
        title: "密码修改成功",
        message: `用户 [${passwordTargetUser.email}] 的登录密码已更新`,
      });
    } catch (err: unknown) {
      setFeedback({
        variant: "error",
        title: "密码修改失败",
        message: getErrorMessage(err, "未能修改该用户的登录密码"),
      });
    } finally {
      setIsSavingPassword(false);
    }
  };

  const toggleRole = (roleCode: string, list: string[], setList: (v: string[]) => void) => {
    if (list.includes(roleCode)) {
      setList(list.filter((r) => r !== roleCode));
    } else {
      setList([...list, roleCode]);
    }
  };

  return (
    <>
      <PageMeta
        title="用户管理 | 小灵"
        description="管理系统用户与其关联的安全角色、账号状态，支持即时增删改查与密码重置"
      />

      <div className="space-y-5">
        <div className="rounded-2xl border border-gray-200 bg-white p-5 lg:p-6 dark:border-gray-800 dark:bg-white/[0.03]">
          {/* Header Action Bar */}
          <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3 mb-4">
            <div>
              <div className="flex items-center gap-2">
                <span className="w-2 h-2 rounded-full bg-brand-500 animate-pulse" />
                <h3 className="text-[15px] font-semibold text-gray-800 dark:text-white">
                  用户管理
                </h3>
              </div>
            </div>

            <div className="flex items-center gap-3">
              <div className="relative w-48 sm:w-60">
                <span className="absolute inset-y-0 left-0 flex items-center pl-2.5 pointer-events-none text-gray-400">
                  <SearchIcon className="w-3.5 h-3.5" />
                </span>
                <input
                  type="text"
                  placeholder="搜索邮箱账号..."
                  value={searchKeyword}
                  onChange={(e) => {
                    setSearchKeyword(e.target.value);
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
                aria-label="筛选状态"
                className="px-3 py-1.5 text-[12.5px] rounded-lg border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800 text-gray-800 dark:text-gray-200 focus:outline-none focus:border-brand-500 cursor-pointer"
              >
                <option value="active">正常</option>
                <option value="disabled">停用</option>
                <option value="">全部</option>
              </select>

              {passwordLoginEnabled && (
                <button
                  type="button"
                  onClick={handleOpenCreateModal}
                  className="px-3.5 py-1.5 rounded-lg bg-brand-500 hover:bg-brand-600 text-white text-[12.5px] font-medium transition shrink-0 cursor-pointer shadow-xs"
                >
                  + 新增
                </button>
              )}
            </div>
          </div>

          {/* Table Container */}
          {loading ? (
            <div className="flex justify-center py-12">
              <SpinnerTwo />
            </div>
          ) : users.length === 0 ? (
            <div className="text-center py-10 text-[13px] text-gray-400 border border-dashed border-gray-200 dark:border-gray-800 rounded-xl">
              {forbidden
                ? "当前角色无权查看该模块数据。"
                : searchKeyword
                  ? "未搜索到匹配的用户账号。"
                  : "暂无注册用户，请点击上方按钮添加新用户。"}
            </div>
          ) : (
            <>
              <TableContainer>
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableCell isHeader className="text-[13px]">邮箱</TableCell>
                      <TableCell isHeader className="text-[13px]">状态</TableCell>
                      <TableCell isHeader className="text-[13px]">注册时间</TableCell>
                      <TableCell isHeader className="text-[13px]">最后登录</TableCell>
                      <TableCell isHeader className="text-[13px]">关联角色</TableCell>
                      <TableCell isHeader className="text-[13px]">操作</TableCell>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {users.map((u) => {
                      const isActive = u.status === "active";
                      const isSelf =
                        (currentAdminId && u.id === currentAdminId) ||
                        (currentAdminEmail && u.email.toLowerCase() === currentAdminEmail);
                      const canToggleStatus = !isSelf;
                      const roleCount = (u.roles || []).length;

                      return (
                        <TableRow key={u.id}>
                          <TableCell>
                            {u.email}
                          </TableCell>

                          <TableCell>
                            <Badge color={isActive ? "success" : "light"}>
                              {isActive ? "正常" : "停用"}
                            </Badge>
                          </TableCell>

                          <TableCell tone="muted" tabular className="whitespace-nowrap">
                            {formatDateTime(u.created_at)}
                          </TableCell>

                          <TableCell tone="muted" tabular className="whitespace-nowrap">
                            {u.last_login_at ? formatDateTime(u.last_login_at) : "从未登录"}
                          </TableCell>

                          <TableCell>
                            <ActionBadge
                              active={roleCount > 0}
                              onClick={() => handleOpenRoleModal(u)}
                              title="点击查看并分配/移除角色"
                            >
                              {roleCount} 个角色
                            </ActionBadge>
                          </TableCell>

                          <TableCell className="whitespace-nowrap">
                            <div className="inline-flex items-center gap-1.5">
                              {passwordLoginEnabled && (
                                <TableActionButton
                                  tone="primary"
                                  title="修改该用户的登录密码"
                                  onClick={() => handleOpenPasswordModal(u)}
                                >
                                  密码
                                </TableActionButton>
                              )}

                              {canToggleStatus && (
                                <TableActionButton
                                  tone={isActive ? "warning" : "success"}
                                  title={isActive ? "停用该账号" : "启用该账号"}
                                  onClick={() => setStatusTargetUser(u)}
                                >
                                  {isActive ? "停用" : "启用"}
                                </TableActionButton>
                              )}
                            </div>
                          </TableCell>
                        </TableRow>
                      );
                    })}
                  </TableBody>
                </Table>
              </TableContainer>

              <Pagination
                total={totalUsers}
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

      {/* Create User Modal */}
      <Modal
        isOpen={isCreateModalOpen}
        onClose={() => setIsCreateModalOpen(false)}
        className="max-w-lg p-6"
      >
        <div className="space-y-4">
          <h3 className="text-[15px] font-semibold text-gray-800 dark:text-white">
            添加系统用户并分配角色
          </h3>

          <form onSubmit={handleCreateSubmit} className="space-y-4 pt-1">
            <div>
              <Label>登录邮箱 *</Label>
              <Input
                type="email"
                maxLength={128}
                value={createEmail}
                onChange={(e) => setCreateEmail(e.target.value)}
                placeholder="例如: developer@example.com"
                required
              />
            </div>

            <div>
              <Label>初始登录密码 * (至少 6 位)</Label>
              <Input
                type="password"
                value={createPassword}
                onChange={(e) => setCreatePassword(e.target.value)}
                placeholder="设置该用户的初始密码"
                required
              />
            </div>

            <div>
              <Label>账号初始状态</Label>
              <div className="flex items-center gap-4 mt-1.5">
                <label className="inline-flex items-center gap-1.5 text-[13px] text-gray-700 dark:text-gray-300 cursor-pointer">
                  <input
                    type="radio"
                    name="createStatus"
                    value="active"
                    checked={createStatus === "active"}
                    onChange={() => setCreateStatus("active")}
                    className="accent-brand-500"
                  />
                  <span>正常</span>
                </label>
                <label className="inline-flex items-center gap-1.5 text-[13px] text-gray-700 dark:text-gray-300 cursor-pointer">
                  <input
                    type="radio"
                    name="createStatus"
                    value="disabled"
                    checked={createStatus === "disabled"}
                    onChange={() => setCreateStatus("disabled")}
                    className="accent-brand-500"
                  />
                  <span>停用</span>
                </label>
              </div>
            </div>

            <div>
              <Label>分配初始角色</Label>
              <div className="grid grid-cols-2 gap-2 mt-2 max-h-48 overflow-y-auto p-2 border border-gray-200 dark:border-gray-800 rounded-xl">
                {availableRoles.map((r) => {
                  const checked = createRoles.includes(r.role_code);
                  return (
                    <label
                      key={r.role_code}
                      className={`flex items-center gap-2 p-2 rounded-lg border text-[12.5px] cursor-pointer transition ${
                        checked
                          ? "border-brand-500 bg-brand-50/50 dark:bg-brand-950/20 text-brand-600 dark:text-brand-300 font-medium"
                          : "border-gray-200 dark:border-gray-700 text-gray-600 dark:text-gray-400 hover:bg-gray-50 dark:hover:bg-gray-800"
                      }`}
                    >
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={() => toggleRole(r.role_code, createRoles, setCreateRoles)}
                        className="rounded accent-brand-500"
                      />
                      <span className="truncate">{r.role_name || r.role_code}</span>
                    </label>
                  );
                })}
              </div>
            </div>

            <div className="flex justify-end gap-3 pt-3">
              <Button
                variant="outline"
                type="button"
                onClick={() => setIsCreateModalOpen(false)}
                disabled={isCreating}
                className="text-[13px]"
              >
                取消
              </Button>
              <Button
                type="submit"
                disabled={isCreating}
                className="bg-brand-500 hover:bg-brand-600 text-white text-[13px]"
              >
                {isCreating ? "正在创建..." : "确认添加"}
              </Button>
            </div>
          </form>
        </div>
      </Modal>

      {/* Role Transfer Modal (角色分配与移除) */}
      <Modal
        isOpen={Boolean(roleModalUser)}
        onClose={() => !isSavingRoles && setRoleModalUser(null)}
        className="max-w-4xl p-6"
      >
        <div className="space-y-4">
          <div className="space-y-1">
            <h3 className="text-[16px] font-semibold text-gray-800 dark:text-white flex items-center gap-2 flex-wrap">
              <span className="font-mono text-[14px] text-brand-600 dark:text-brand-400">
                {roleModalUser?.email}
              </span>
            </h3>
          </div>

          <div>
            <Label className="mb-2">关联角色</Label>
            <RoleTransfer
              allRoles={availableRoles}
              selectedCodes={roleModalSelectedCodes}
              onChange={setRoleModalSelectedCodes}
            />
          </div>

          <div className="flex justify-end gap-3 pt-2 border-t border-gray-100 dark:border-gray-800">
            <Button
              variant="outline"
              type="button"
              onClick={() => setRoleModalUser(null)}
              disabled={isSavingRoles}
              className="text-[13px]"
            >
              取消
            </Button>
            <Button
              type="button"
              onClick={handleSaveUserRoles}
              disabled={isSavingRoles}
              className="bg-brand-500 hover:bg-brand-600 text-white text-[13px]"
            >
              {isSavingRoles ? "正在保存..." : "保存"}
            </Button>
          </div>
        </div>
      </Modal>

      {/* Status Toggle Confirmation Modal (停用 / 启用) */}
      <Modal
        isOpen={Boolean(statusTargetUser)}
        onClose={() => !isUpdatingStatus && setStatusTargetUser(null)}
        className="max-w-md p-6"
      >
        <div className="space-y-4">
          <div
            className={`w-12 h-12 rounded-full flex items-center justify-center mx-auto text-xl font-bold ${
              statusTargetUser?.status === "active"
                ? "bg-amber-100 text-amber-600 dark:bg-amber-950/50 dark:text-amber-400"
                : "bg-emerald-100 text-emerald-600 dark:bg-emerald-950/50 dark:text-emerald-400"
            }`}
          >
            !
          </div>

          <div className="text-center">
            <h3 className="text-[16px] font-bold text-gray-800 dark:text-white">
              {statusTargetUser?.status === "active"
                ? "确定要停用该账号吗？"
                : "确定要启用该账号吗？"}
            </h3>
            <p className="text-[13px] text-gray-500 dark:text-gray-400 mt-2">
              {statusTargetUser?.status === "active" ? (
                <>
                  即将停用用户{" "}
                  <span className="font-mono font-semibold text-gray-800 dark:text-gray-200">
                    {statusTargetUser?.email}
                  </span>
                  。停用后该账号将无法登录管理台，可随时重新启用。
                </>
              ) : (
                <>
                  即将恢复启用用户{" "}
                  <span className="font-mono font-semibold text-gray-800 dark:text-gray-200">
                    {statusTargetUser?.email}
                  </span>
                  ，启用后可正常登录使用。
                </>
              )}
            </p>
          </div>

          <div className="flex justify-center gap-3 pt-2">
            <Button
              variant="outline"
              type="button"
              onClick={() => setStatusTargetUser(null)}
              disabled={isUpdatingStatus}
              className="text-[13px]"
            >
              取消
            </Button>
            <Button
              type="button"
              onClick={handleConfirmToggleStatus}
              disabled={isUpdatingStatus}
              className={`text-white text-[13px] ${
                statusTargetUser?.status === "active"
                  ? "bg-amber-600 hover:bg-amber-700"
                  : "bg-emerald-600 hover:bg-emerald-700"
              }`}
            >
              {isUpdatingStatus ? "正在处理..." : "确认"}
            </Button>
          </div>
        </div>
      </Modal>

      {/* Change Password Modal */}
      <Modal
        isOpen={Boolean(passwordTargetUser)}
        onClose={() => !isSavingPassword && setPasswordTargetUser(null)}
        className="max-w-md p-6"
      >
        <div className="space-y-4">
          <div className="space-y-1">
            <h3 className="text-[15px] font-semibold text-gray-800 dark:text-white">
              修改密码
            </h3>
            <p className="text-[12.5px] text-gray-500 dark:text-gray-400">
              <span className="font-mono">{passwordTargetUser?.email}</span>
            </p>
          </div>

          <form onSubmit={handlePasswordSubmit} className="space-y-4 pt-1">
            <div>
              <Label>新密码 *</Label>
              <Input
                type="password"
                value={newPassword}
                onChange={(e) => setNewPassword(e.target.value)}
                placeholder="请输入新密码（至少 8 位，含字母与数字）"
                required
              />
            </div>

            <div>
              <Label>确认新密码 *</Label>
              <Input
                type="password"
                value={confirmPassword}
                onChange={(e) => setConfirmPassword(e.target.value)}
                placeholder="请再次输入新密码"
                required
              />
            </div>

            <div className="rounded-xl bg-gray-50 dark:bg-gray-800/60 border border-gray-200/70 dark:border-gray-700/60 p-3 space-y-1.5 text-[12px]">
              <div className={`flex items-center gap-1.5 ${pwdHasMinLen ? "text-emerald-600 dark:text-emerald-400" : "text-gray-500 dark:text-gray-400"}`}>
                <span>{pwdHasMinLen ? "✓" : "○"}</span>
                <span>长度至少 8 位</span>
              </div>
              <div className={`flex items-center gap-1.5 ${pwdHasLetterAndDigit ? "text-emerald-600 dark:text-emerald-400" : "text-gray-500 dark:text-gray-400"}`}>
                <span>{pwdHasLetterAndDigit ? "✓" : "○"}</span>
                <span>同时包含英文字母和数字</span>
              </div>
              <div className={`flex items-center gap-1.5 ${pwdMatches ? "text-emerald-600 dark:text-emerald-400" : "text-gray-500 dark:text-gray-400"}`}>
                <span>{pwdMatches ? "✓" : "○"}</span>
                <span>两次输入密码一致</span>
              </div>
            </div>

            <div className="flex justify-end gap-3 pt-2">
              <Button
                variant="outline"
                type="button"
                onClick={() => setPasswordTargetUser(null)}
                disabled={isSavingPassword}
                className="text-[13px]"
              >
                取消
              </Button>
              <Button
                type="submit"
                disabled={!canSubmitPassword}
                className="bg-brand-500 hover:bg-brand-600 text-white text-[13px] disabled:opacity-45 disabled:cursor-not-allowed"
              >
                {isSavingPassword ? "正在保存..." : "确认"}
              </Button>
            </div>
          </form>
        </div>
      </Modal>
    </>
  );
}
