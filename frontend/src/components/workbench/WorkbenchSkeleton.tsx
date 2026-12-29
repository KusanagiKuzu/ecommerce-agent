export function WorkbenchSkeleton({ type }: { type: string }) {
  return (
    <div aria-hidden="true" className="mt-4 space-y-3">
      {type === "market_trend" ? (
        ["w-full", "w-3/4", "w-2/5"].map(width => (
          <div key={width} className="space-y-2">
            <div className="wb-shimmer h-3 w-16" />
            <div className={`wb-shimmer h-2 ${width}`} />
          </div>
        ))
      ) : type === "product_list" ? (
        [0, 1, 2].map(row => (
          <div key={row} className="flex items-center gap-3">
            <div className="wb-shimmer size-12" />
            <div className="flex-1 space-y-2">
              <div className="wb-shimmer h-3 w-4/5" />
              <div className="wb-shimmer h-3 w-1/3" />
            </div>
          </div>
        ))
      ) : (
        <>
          <div className="wb-shimmer h-3 w-full" />
          <div className="wb-shimmer h-3 w-11/12" />
          <div className="wb-shimmer h-3 w-2/3" />
        </>
      )}
    </div>
  );
}
