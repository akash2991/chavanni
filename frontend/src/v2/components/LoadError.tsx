import React from "react";
import { Button, Callout } from "../../components/ui";

export const LoadError: React.FC<{ title: string; message: string; onRetry: () => void }> = ({
  title,
  message,
  onRetry,
}) => (
  <Callout
    tone="error"
    title={title}
    action={
      <Button size="sm" onClick={onRetry}>
        Try again
      </Button>
    }
  >
    {message}
  </Callout>
);
