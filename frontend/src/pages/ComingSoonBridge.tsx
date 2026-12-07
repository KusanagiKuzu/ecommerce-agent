import { useQuery } from "@tanstack/react-query";
import { ArrowUpRight, Layers } from "lucide-react";
import { operationsApi } from "@/api/operations";
import { AppShell } from "@/components/layout/AppShell";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";

interface ComingSoonBridgeProps {
  title: string;
  phase: string;
  description: string;
  legacyHref: string;
}

export function ComingSoonBridge({
  title,
  phase,
  description,
  legacyHref,
}: ComingSoonBridgeProps) {
  const statusQuery = useQuery({
    queryKey: ["system-status"],
    queryFn: operationsApi.getStatus,
    staleTime: 30_000,
  });

  return (
    <AppShell title={title} status={statusQuery.data}>
      <Card className="mx-auto mt-10 max-w-lg">
        <CardContent className="p-7 text-center space-y-4">
          <div className="mx-auto flex h-11 w-11 items-center justify-center rounded-xl bg-primary-soft text-primary">
            <Layers className="h-5 w-5" />
          </div>
          <div className="space-y-1.5">
            <div className="flex items-center justify-center gap-2">
              <h2 className="text-base font-semibold text-foreground">{title}</h2>
              <Badge variant="primary">{phase} 迁移计划</Badge>
            </div>
            <p className="text-xs leading-relaxed text-muted-foreground">
              {description}
            </p>
          </div>
          <div className="pt-2">
            <Button asChild>
              <a href={legacyHref}>
                在旧版工作台打开此模块
                <ArrowUpRight className="h-4 w-4" />
              </a>
            </Button>
          </div>
        </CardContent>
      </Card>
    </AppShell>
  );
}
