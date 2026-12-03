import React, { useEffect } from "react";

interface PageMetaProps {
  title: string;
  description?: string;
}

const PageMeta: React.FC<PageMetaProps> = ({ title, description }) => {
  useEffect(() => {
    if (title) {
      document.title = title;
    }
    if (description) {
      let metaDesc = document.querySelector('meta[name="description"]');
      if (!metaDesc) {
        metaDesc = document.createElement("meta");
        metaDesc.setAttribute("name", "description");
        document.head.appendChild(metaDesc);
      }
      metaDesc.setAttribute("content", description);
    }
  }, [title, description]);

  return null;
};

export const AppWrapper: React.FC<{ children: React.ReactNode }> = ({
  children,
}) => <>{children}</>;

export default PageMeta;
