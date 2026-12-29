import type { ReactNode } from "react";
import { motion, MotionConfig } from "motion/react";

export const WB_EASE = [0.22, 1, 0.36, 1] as const;
export const WB_TRANSITION = { duration: 0.24, ease: WB_EASE };

export function WorkbenchMotionRoot({ children }: { children: ReactNode }) {
  return <MotionConfig reducedMotion="user">{children}</MotionConfig>;
}

export function ChatMessageMotion({ children, isNew, className }: {
  children: ReactNode;
  isNew: boolean;
  className?: string;
}) {
  return (
    <motion.div className={className}
      initial={isNew ? { opacity: 0, y: 5 } : false}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.18, ease: WB_EASE }}>
      {children}
    </motion.div>
  );
}
