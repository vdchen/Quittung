import {
  Calculator,
  FileText,
  LayoutDashboard,
  LogOut,
  Receipt as ReceiptIcon,
  Settings,
} from "lucide-react";
import { NavLink, Outlet } from "react-router-dom";
import { useAuth } from "../context/AuthContext";

const navItems = [
  { to: "/", label: "Dashboard", icon: LayoutDashboard, end: true },
  { to: "/receipts", label: "Receipts", icon: FileText, end: false },
  { to: "/tax", label: "Tax Calculator", icon: Calculator, end: false },
  { to: "/settings", label: "Settings", icon: Settings, end: false },
];

export default function Layout() {
  const { user, logout } = useAuth();

  return (
    <div className="min-h-screen flex bg-slate-50 text-slate-900">
      <aside className="w-60 shrink-0 bg-white border-r border-slate-200 flex flex-col justify-between sticky top-0 h-screen">
        <div>
          <div className="px-5 py-5 border-b border-slate-100 flex items-center gap-2.5">
            <div className="h-9 w-9 rounded-lg bg-slate-900 text-white flex items-center justify-center">
              <ReceiptIcon className="h-5 w-5" />
            </div>
            <div>
              <div className="font-semibold text-sm tracking-tight text-slate-900">
                Quittung
              </div>
              <div className="text-[11px] text-slate-500">
                v2.0.0 · Tax Cabinet
              </div>
            </div>
          </div>

          <nav className="p-3 space-y-1" aria-label="Main navigation">
            {navItems.map((item) => {
              const Icon = item.icon;
              return (
                <NavLink
                  key={item.to}
                  to={item.to}
                  end={item.end}
                  className={({ isActive }) =>
                    `flex items-center gap-3 px-3 py-2.5 rounded-lg text-sm font-medium transition-colors ${
                      isActive
                        ? "bg-slate-900 text-white"
                        : "text-slate-600 hover:bg-slate-100 hover:text-slate-900"
                    }`
                  }
                >
                  <Icon className="h-4 w-4" />
                  <span>{item.label}</span>
                </NavLink>
              );
            })}
          </nav>
        </div>

        <div className="p-4 border-t border-slate-100">
          <div className="mb-3 px-1">
            <div className="text-xs font-medium text-slate-900 truncate">
              {user?.full_name || user?.email}
            </div>
            <div className="text-[11px] text-slate-500 capitalize">
              {user?.tax_profile ?? "employee"} profile
            </div>
          </div>
          <button
            type="button"
            onClick={() => void logout()}
            className="w-full flex items-center justify-center gap-2 px-3 py-2 rounded-lg text-xs font-medium text-slate-700 border border-slate-200 hover:bg-slate-50 transition-colors cursor-pointer"
          >
            <LogOut className="h-3.5 w-3.5" />
            <span>Sign out</span>
          </button>
        </div>
      </aside>

      <main className="flex-1 min-w-0 p-6 md:p-8 max-w-6xl mx-auto w-full">
        <Outlet />
      </main>
    </div>
  );
}
