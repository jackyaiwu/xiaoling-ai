import React, { useState, useEffect, useCallback } from "react";
import { Link, useLocation } from "react-router";
import { useSidebar } from "../../context/SidebarContext";
import { ENABLE_ENV_SWITCHER } from "../../config/envConfig";
import { EnvSwitcher } from "./EnvSwitcher";
import {
  BoltIcon,
  BoxIconLine,
  ChevronDownIcon,
} from "../../icons";

interface SubItem {
  name: string;
  path: string;
}

interface NavItem {
  name: string;
  icon: React.ReactNode;
  path?: string;
  subItems?: SubItem[];
}

const navItems: NavItem[] = [
  {
    name: "控制台",
    icon: <BoxIconLine className="w-5 h-5" />,
    path: "/",
  },
  {
    name: "硬件设备",
    icon: (
      <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
        <path
          strokeLinecap="round"
          strokeLinejoin="round"
          strokeWidth={1.8}
          d="M9.75 17L9 20l-1 1h8l-1-1-.75-3M3 13h18M5 17h14a2 2 0 002-2V5a2 2 0 00-2-2H5a2 2 0 00-2 2v10a2 2 0 002 2z"
        />
      </svg>
    ),
    subItems: [
      { name: "待配对设备", path: "/devices/pending" },
      { name: "设备管理", path: "/devices/list" },
      { name: "通知管理", path: "/devices/notifications" },
    ],
  },
  {
    name: "智能体",
    icon: (
      <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
        <path
          strokeLinecap="round"
          strokeLinejoin="round"
          strokeWidth={1.8}
          d="M12 2v3m-8 6a2 2 0 012-2h12a2 2 0 012 2v7a3 3 0 01-3 3H7a3 3 0 01-3-3v-7zm-2 4h2m16 0h2m-11 0h.01M15 15h.01"
        />
      </svg>
    ),
    subItems: [
      { name: "模型管理", path: "/ai/providers" },
      { name: "MCP工具", path: "/ai/mcp-tools" },
      { name: "智能体管理", path: "/ai/agents" },
    ],
  },
  {
    name: "演练场",
    icon: (
      <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
        <path
          strokeLinecap="round"
          strokeLinejoin="round"
          strokeWidth={1.8}
          d="M9 3v2m6-2v2M9 19v2m6-2v2M5 9H3m2 6H3m18-6h-2m2 6h-2M7 19h10a2 2 0 002-2V7a2 2 0 00-2-2H7a2 2 0 00-2 2v10a2 2 0 002 2zM9 9h6v6H9V9z"
        />
      </svg>
    ),
    subItems: [
      { name: "硬件测试", path: "/playground/hardware-test" },
    ],
  },
  {
    name: "权限管理",
    icon: (
      <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
        <path
          strokeLinecap="round"
          strokeLinejoin="round"
          strokeWidth={1.8}
          d="M12 3l7 4v5c0 4.5-3 7.8-7 9-4-1.2-7-4.5-7-9V7l7-4zm0 5a2 2 0 100 4 2 2 0 000-4zm-3.5 7.5a4.5 4.5 0 017 0"
        />
      </svg>
    ),
    subItems: [
      { name: "角色管理", path: "/system/roles" },
      { name: "用户管理", path: "/system/user-roles" },
    ],
  },
  {
    name: "系统管理",
    icon: <BoltIcon className="w-5 h-5" />,
    subItems: [
      { name: "参数配置", path: "/system/configurations" },
      { name: "数据字典", path: "/system/dictionaries" },
    ],
  },
];

const AppSidebar: React.FC = () => {
  const { isExpanded, isHovered, isMobileOpen, setIsHovered } = useSidebar();
  const location = useLocation();

  // 手风琴模式：同一时刻最多仅有一个子菜单展开，点击其他项时自动 fold 回去
  const [openSubmenu, setOpenSubmenu] = useState<string | null>(null);

  const isActive = useCallback(
    (path?: string) => {
      if (!path) return false;
      if (path === "/" && location.pathname === "/") return true;
      if (path !== "/" && location.pathname.startsWith(path)) return true;
      return false;
    },
    [location.pathname],
  );

  const isGroupActive = useCallback(
    (subItems?: SubItem[]) => {
      if (!subItems) return false;
      return subItems.some((sub) => location.pathname.startsWith(sub.path));
    },
    [location.pathname],
  );

  useEffect(() => {
    let matchedGroup: string | null = null;
    navItems.forEach((item) => {
      if (item.subItems && isGroupActive(item.subItems)) {
        matchedGroup = item.name;
      }
    });
    setOpenSubmenu(matchedGroup);
  }, [location.pathname, isGroupActive]);

  const handleSubmenuToggle = (name: string) => {
    setOpenSubmenu((prev) => (prev === name ? null : name));
  };

  const handleDirectItemClick = () => {
    setOpenSubmenu(null);
  };

  const expanded = isExpanded || isHovered;

  return (
    <aside
      className={`fixed top-0 left-0 z-40 h-screen transition-all duration-300 ease-in-out bg-white border-r border-gray-200 dark:bg-gray-900 dark:border-gray-800 flex flex-col ${
        expanded ? "w-[220px]" : "w-[80px]"
      } ${isMobileOpen ? "translate-x-0" : "-translate-x-full lg:translate-x-0"}`}
      onMouseEnter={() => setIsHovered(true)}
      onMouseLeave={() => setIsHovered(false)}
    >
      {/* Brand Logo Header */}
      <div className="flex items-center gap-3 px-4.5 h-16 border-b border-gray-100 dark:border-gray-800">
        <img
          src="/logo.png"
          alt="小灵 Logo"
          className="w-9 h-9 rounded-xl object-contain drop-shadow-sm shrink-0"
        />
        {expanded && (
          <span className="font-bold text-gray-800 dark:text-white text-[17px] tracking-wide truncate">
            小灵
          </span>
        )}
      </div>

      {/* Nav Menu */}
      <div className="flex-1 overflow-y-auto px-3 py-4 space-y-1.5 scrollbar-thin">
        {navItems.map((item) => {
          if (item.subItems) {
            const hasActiveChild = isGroupActive(item.subItems);
            const isOpen = openSubmenu === item.name;

            return (
              <div key={item.name} className="space-y-1">
                <button
                  type="button"
                  onClick={() => handleSubmenuToggle(item.name)}
                  className={`w-full flex items-center justify-between px-3 py-2.5 rounded-xl text-[13px] font-medium transition cursor-pointer ${
                    hasActiveChild
                      ? "text-brand-500 bg-brand-25 dark:bg-brand-950/40"
                      : "text-gray-600 hover:text-gray-900 hover:bg-gray-100 dark:text-gray-400 dark:hover:text-gray-200 dark:hover:bg-gray-800"
                  }`}
                >
                  <div className="flex items-center gap-3 overflow-hidden">
                    <span className="w-5 h-5 flex items-center justify-center shrink-0 [&>svg]:w-5 [&>svg]:h-5">
                      {item.icon}
                    </span>
                    {expanded && <span className="truncate">{item.name}</span>}
                  </div>
                  {expanded && (
                    <span
                      className={`transition-transform duration-200 shrink-0 ${
                        isOpen ? "rotate-180" : ""
                      }`}
                    >
                      <ChevronDownIcon className="w-4 h-4" />
                    </span>
                  )}
                </button>

                {expanded && isOpen && (
                  <div className="pl-9 space-y-1 pt-0.5">
                    {item.subItems.map((sub) => {
                      const active = isActive(sub.path);
                      return (
                        <Link
                          key={sub.path}
                          to={sub.path}
                          className={`block px-3 py-2 rounded-lg text-[12px] font-medium transition ${
                            active
                              ? "text-brand-600 font-semibold bg-brand-50 dark:bg-brand-900/30 dark:text-brand-400"
                              : "text-gray-500 hover:text-gray-900 hover:bg-gray-50 dark:text-gray-400 dark:hover:text-gray-200 dark:hover:bg-gray-800/60"
                          }`}
                        >
                          {sub.name}
                        </Link>
                      );
                    })}
                  </div>
                )}
              </div>
            );
          }

          const active = isActive(item.path);
          return (
            <Link
              key={item.name}
              to={item.path || "/"}
              onClick={handleDirectItemClick}
              className={`flex items-center gap-3 px-3 py-2.5 rounded-xl text-[13px] font-medium transition ${
                active
                  ? "bg-brand-500 text-white font-semibold shadow-sm"
                  : "text-gray-600 hover:text-gray-900 hover:bg-gray-100 dark:text-gray-400 dark:hover:text-gray-200 dark:hover:bg-gray-800"
              }`}
            >
              <span className="w-5 h-5 flex items-center justify-center shrink-0 [&>svg]:w-5 [&>svg]:h-5">
                {item.icon}
              </span>
              {expanded && <span className="truncate">{item.name}</span>}
            </Link>
          );
        })}
      </div>

      {/* Footer Environment Switcher */}
      {ENABLE_ENV_SWITCHER && <EnvSwitcher expanded={expanded} />}
    </aside>
  );
};

export default AppSidebar;
