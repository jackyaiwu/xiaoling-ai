import React, { ReactNode } from "react";

// Props for Table
interface TableProps {
  children: ReactNode;
  className?: string;
}

// Props for TableHeader
interface TableHeaderProps {
  children: ReactNode;
  className?: string;
}

// Props for TableBody
interface TableBodyProps {
  children: ReactNode;
  className?: string;
}

// Props for TableRow
interface TableRowProps {
  children: ReactNode;
  className?: string;
  onClick?: () => void;
}

// Props for TableCell
export type TableCellTone = "primary" | "muted";

interface TableCellProps {
  children: ReactNode;
  isHeader?: boolean;
  tone?: TableCellTone;
  tabular?: boolean;
  className?: string;
  colSpan?: number;
}

// Table Container Wrapper
export const TableContainer: React.FC<{ children: ReactNode; className?: string }> = ({
  children,
  className = "",
}) => {
  return (
    <div className={`overflow-hidden rounded-xl border border-gray-200 bg-white shadow-xs ${className}`}>
      <div className="max-w-full overflow-x-auto">{children}</div>
    </div>
  );
};

// Table Component
const Table: React.FC<TableProps> = ({ children, className = "" }) => {
  return (
    <table className={`min-w-full border-collapse text-left ${className}`}>
      {children}
    </table>
  );
};

// TableHeader Component
const TableHeader: React.FC<TableHeaderProps> = ({ children, className = "" }) => {
  return (
    <thead className={`border-b border-gray-200 bg-gray-50/80 ${className}`}>
      {children}
    </thead>
  );
};

// TableBody Component
const TableBody: React.FC<TableBodyProps> = ({ children, className = "" }) => {
  return (
    <tbody className={`divide-y divide-gray-200 bg-white ${className}`}>
      {children}
    </tbody>
  );
};

// TableRow Component
const TableRow: React.FC<TableRowProps> = ({ children, className = "", onClick }) => {
  return (
    <tr
      onClick={onClick}
      className={`transition-colors hover:bg-gray-50/75 ${onClick ? "cursor-pointer" : ""} ${className}`}
    >
      {children}
    </tr>
  );
};

// TableCell Component
const TableCell: React.FC<TableCellProps> = ({
  children,
  isHeader = false,
  tone = "primary",
  tabular = false,
  className = "",
  colSpan,
}) => {
  const CellTag = isHeader ? "th" : "td";
  const toneClass =
    tone === "muted"
      ? "text-gray-400 dark:text-gray-500"
      : "text-gray-950 dark:text-white";
  const defaultClasses = isHeader
    ? "px-5 py-3.5 text-left text-[13px] font-semibold text-gray-500 dark:text-gray-400 whitespace-nowrap"
    : `px-5 py-3.5 text-[13px] font-normal align-middle ${toneClass}${tabular ? " tabular-nums" : ""}`;

  return (
    <CellTag className={`${defaultClasses} ${className}`} colSpan={colSpan}>
      {children}
    </CellTag>
  );
};

export { Table, TableHeader, TableBody, TableRow, TableCell };
