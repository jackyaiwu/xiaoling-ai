import { useEffect, useState, useCallback } from "react";
import { Link } from "react-router";
import PageMeta from "../../../components/common/PageMeta";
import Badge from "../../../components/ui/badge/Badge";
import SpinnerTwo from "../../../components/ui/spinner/SpinnerTwo";
import { deviceService, DeviceNotification } from "../../../services/deviceService";
import { aiService } from "../../../services/aiService";
import { formatDateTime } from "../../../utils/date";

function renderNotifStatus(status: string) {
  switch (status) {
    case "sent":
      return <Badge size="sm" color="success">已发送</Badge>;
    case "pending":
      return <Badge size="sm" color="warning">待发送</Badge>;
    case "failed":
      return <Badge size="sm" color="error">发送失败</Badge>;
    default:
      return <Badge size="sm" color="light">{status}</Badge>;
  }
}

export default function DashboardPage() {
  const [loading, setLoading] = useState(true);
  const [boundCount, setBoundCount] = useState(0);
  const [pendingCount, setPendingCount] = useState(0);
  const [agentCount, setAgentCount] = useState(0);
  const [providerCount, setProviderCount] = useState(0);
  const [recentNotifications, setRecentNotifications] = useState<DeviceNotification[]>([]);
  const [notifTotal, setNotifTotal] = useState(0);

  const fetchDashboardData = useCallback(async () => {
    try {
      const [boundRes, pendingRes, agentsRes, providersRes, notifRes] = await Promise.all([
        deviceService.listBoundDevices(1, 1).catch(() => null),
        deviceService.listPendingDevices(1, 1).catch(() => null),
        aiService.listAgents({ page: 1, size: 1 }).catch(() => null),
        aiService.listProviders({ page: 1, size: 1 }).catch(() => null),
        deviceService.listNotifications({ page: 1, size: 6 }).catch(() => null),
      ]);

      if (boundRes) setBoundCount(boundRes.total);
      if (pendingRes) setPendingCount(pendingRes.total);
      if (agentsRes) setAgentCount(agentsRes.total);
      if (providersRes) setProviderCount(providersRes.total);
      if (notifRes) {
        setRecentNotifications(notifRes.items || []);
        setNotifTotal(notifRes.total || 0);
      }
    } catch (err) {
      console.error("加载小灵控制台概览失败", err);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchDashboardData();
  }, [fetchDashboardData]);

  return (
    <>
      <PageMeta
        title="控制台 | 小灵"
        description="小灵智能硬件终端、全模态智能体与仿真演练场综合看板"
      />

      {loading ? (
        <div className="flex justify-center items-center py-24">
          <SpinnerTwo />
        </div>
      ) : (
        <div className="space-y-6">
          {/* 核心资产 KPI 卡片 */}
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4 lg:gap-6">
            <Link
              to="/ai/providers"
              className="rounded-2xl border border-gray-200 bg-white p-5 flex items-center justify-between shadow-xs dark:border-gray-800 dark:bg-white/[0.03] hover:border-emerald-500/40 transition group cursor-pointer"
            >
              <div>
                <p className="text-[13px] font-medium text-gray-500 dark:text-gray-400">
                  模型数量
                </p>
                <h3 className="text-2xl font-bold tabular-nums text-emerald-600 dark:text-emerald-400 mt-1">
                  {providerCount} <span className="text-[13px] font-normal text-gray-400">个</span>
                </h3>
                <p className="text-[12px] text-gray-400 mt-1">管理全模态模型 →</p>
              </div>
              <div className="w-11 h-11 rounded-xl bg-emerald-50 text-emerald-600 dark:bg-emerald-900/30 dark:text-emerald-400 flex items-center justify-center shrink-0">
                <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M19 11H5m14 0a2 2 0 012 2v6a2 2 0 01-2 2H5a2 2 0 01-2-2v-6a2 2 0 012-2m14 0V9a2 2 0 00-2-2M5 11V9a2 2 0 012-2m0 0V5a2 2 0 012-2h6a2 2 0 012 2v2M7 7h10" />
                </svg>
              </div>
            </Link>

            <Link
              to="/ai/agents"
              className="rounded-2xl border border-gray-200 bg-white p-5 flex items-center justify-between shadow-xs dark:border-gray-800 dark:bg-white/[0.03] hover:border-purple-500/40 transition group cursor-pointer"
            >
              <div>
                <p className="text-[13px] font-medium text-gray-500 dark:text-gray-400">
                  智能体数量
                </p>
                <h3 className="text-2xl font-bold tabular-nums text-purple-600 dark:text-purple-400 mt-1">
                  {agentCount} <span className="text-[13px] font-normal text-gray-400">个</span>
                </h3>
                <p className="text-[12px] text-gray-400 mt-1">管理智能体 →</p>
              </div>
              <div className="w-11 h-11 rounded-xl bg-purple-50 text-purple-600 dark:bg-purple-900/30 dark:text-purple-400 flex items-center justify-center shrink-0">
                <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M13 10V3L4 14h7v7l9-11h-7z" />
                </svg>
              </div>
            </Link>

            <Link
              to="/devices/pending"
              className="rounded-2xl border border-gray-200 bg-white p-5 flex items-center justify-between shadow-xs dark:border-gray-800 dark:bg-white/[0.03] hover:border-amber-500/40 transition group cursor-pointer"
            >
              <div>
                <p className="text-[13px] font-medium text-gray-500 dark:text-gray-400">
                  待配对设备
                </p>
                <h3 className="text-2xl font-bold tabular-nums text-amber-500 mt-1">
                  {pendingCount} <span className="text-[13px] font-normal text-gray-400">台</span>
                </h3>
                <p className="text-[12px] text-amber-600/80 dark:text-amber-400/80 mt-1">
                  {pendingCount > 0 ? "有新设备等待配对 →" : "进入配对雷达 →"}
                </p>
              </div>
              <div className="w-11 h-11 rounded-xl bg-amber-50 text-amber-500 dark:bg-amber-900/30 dark:text-amber-400 flex items-center justify-center shrink-0">
                <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M12 9v2m0 4h.01m-6.938 4h13.856c1.54 0 2.502-1.667 1.732-3L13.732 4c-.77-1.333-2.694-1.333-3.464 0L3.34 16c-.77 1.333.192 3 1.732 3z" />
                </svg>
              </div>
            </Link>

            <Link
              to="/devices/list"
              className="rounded-2xl border border-gray-200 bg-white p-5 flex items-center justify-between shadow-xs dark:border-gray-800 dark:bg-white/[0.03] hover:border-brand-500/40 transition group cursor-pointer"
            >
              <div>
                <p className="text-[13px] font-medium text-gray-500 dark:text-gray-400">
                  已绑定设备
                </p>
                <h3 className="text-2xl font-bold tabular-nums text-gray-800 dark:text-white mt-1 group-hover:text-brand-500 transition-colors">
                  {boundCount} <span className="text-[13px] font-normal text-gray-400">台</span>
                </h3>
                <p className="text-[12px] text-gray-400 mt-1">查看设备列表 →</p>
              </div>
              <div className="w-11 h-11 rounded-xl bg-blue-50 text-brand-500 dark:bg-blue-900/30 dark:text-blue-400 flex items-center justify-center shrink-0">
                <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M9 12l2 2 4-4m6 2a9 9 0 11-18 0 9 9 0 0118 0z" />
                </svg>
              </div>
            </Link>
          </div>

          {/* 近期设备通知 & 硬件仿真演练场入口 */}
          <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
            <div className="lg:col-span-2 rounded-2xl border border-gray-200 bg-white p-5 lg:p-6 shadow-xs dark:border-gray-800 dark:bg-white/[0.03]">
              <div className="flex items-center justify-between mb-4">
                <div className="flex items-center gap-2">
                  <h3 className="text-[15px] font-semibold text-gray-800 dark:text-white">
                    近期设备通知
                  </h3>
                  <span className="text-[12px] text-gray-400 tabular-nums">
                    共 {notifTotal} 条
                  </span>
                </div>
                <Link
                  to="/devices/notifications"
                  className="text-[12.5px] text-brand-500 hover:text-brand-600 font-medium"
                >
                  全部通知 →
                </Link>
              </div>

              {recentNotifications.length === 0 ? (
                <div className="py-12 text-center text-[13px] text-gray-400 border border-dashed border-gray-200 dark:border-gray-800 rounded-xl">
                  暂无通知记录
                </div>
              ) : (
                <div className="divide-y divide-gray-100 dark:divide-gray-800">
                  {recentNotifications.map((item) => (
                    <div key={item.id} className="py-3 flex items-center justify-between gap-4">
                      <div className="min-w-0">
                        <div className="flex items-center gap-2">
                          <span className="text-[13px] tabular-nums text-gray-900 dark:text-white font-medium">
                            {item.device_name || item.device_id}
                          </span>
                          <span className="text-[12px] text-gray-400">
                            {item.category}
                          </span>
                        </div>
                        <p className="text-[13px] text-gray-600 dark:text-gray-300 truncate mt-0.5">
                          {item.message}
                        </p>
                      </div>
                      <div className="text-right shrink-0">
                        {renderNotifStatus(item.status)}
                        <div className="text-[12px] tabular-nums text-gray-400 mt-1">
                          {formatDateTime(item.created_at)}
                        </div>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>

            <div className="rounded-2xl border border-gray-200 bg-white p-5 lg:p-6 shadow-xs dark:border-gray-800 dark:bg-white/[0.03] flex flex-col justify-between">
              <div>
                <h3 className="text-[15px] font-semibold text-gray-800 dark:text-white mb-4">
                  硬件仿真演练场
                </h3>

                <div className="space-y-3 text-[13px] text-gray-600 dark:text-gray-300">
                  <div className="p-3 rounded-xl bg-gray-50 dark:bg-gray-800/60">
                    <div className="font-medium text-gray-800 dark:text-white">Opus 实时双流</div>
                    <p className="text-[12px] text-gray-400 mt-0.5">16kHz / 60ms 帧长双向编解码与打断验证</p>
                  </div>
                  <div className="p-3 rounded-xl bg-gray-50 dark:bg-gray-800/60">
                    <div className="font-medium text-gray-800 dark:text-white">ONNX 离线唤醒</div>
                    <p className="text-[12px] text-gray-400 mt-0.5">浏览器本地唤醒词检测与多模态视觉抓拍</p>
                  </div>
                </div>
              </div>

              <Link
                to="/playground/hardware-test"
                className="mt-6 w-full inline-flex items-center justify-center px-4 py-2 rounded-lg bg-brand-500 hover:bg-brand-600 text-white text-[13px] font-medium transition shadow-xs"
              >
                进入演练场 →
              </Link>
            </div>
          </div>
        </div>
      )}
    </>
  );
}
