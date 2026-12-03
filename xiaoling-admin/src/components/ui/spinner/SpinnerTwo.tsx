export default function SpinnerTwo() {
  return (
    <div className="relative h-12 w-12" aria-label="loading" role="status">
      <span className="absolute inset-0 rounded-full border-4 border-brand-200/60 dark:border-brand-800/60" />
      <span className="absolute inset-0 animate-spin rounded-full border-4 border-transparent border-t-brand-500 border-r-brand-500" />
    </div>
  );
}
