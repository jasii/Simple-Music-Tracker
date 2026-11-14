// The wizard's steps after the account. Each gets next/back/finish.
import { Button } from "../../components/ui/button";

export interface StepProps {
  next: () => Promise<void>;
  back?: () => Promise<void>;
  finish: () => Promise<void>;
}

function Done({ finish }: StepProps) {
  return (
    <div className="grid gap-3">
      <h1 className="text-xl font-semibold">You're set up</h1>
      <p className="text-sm text-muted-foreground">
        Add a music library and a Last.fm key in Settings to start tracking releases.
      </p>
      <Button className="justify-self-start" onClick={() => void finish()}>Open the app</Button>
    </div>
  );
}

export const SERVICE_STEPS: Record<string, (props: StepProps) => React.ReactElement> = {
  done: Done,
};
