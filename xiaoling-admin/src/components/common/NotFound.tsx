import React from "react";
import { Link } from "react-router";

const NotFound: React.FC = () => {
  return (
    <div className="flex h-screen flex-col items-center justify-center bg-white dark:bg-gray-900">
      <h1 className="mb-4 text-4xl font-bold text-gray-900 dark:text-white">
        404
      </h1>
      <p className="mb-8 text-lg text-gray-600 dark:text-gray-400">
        页面不存在
      </p>
      <Link
        to="/"
        className="rounded-lg bg-blue-600 px-6 py-2 text-white hover:bg-blue-700 focus:outline-none focus:ring-2 focus:ring-blue-500 focus:ring-offset-2"
      >
        返回首页
      </Link>
    </div>
  );
};

export default NotFound;
