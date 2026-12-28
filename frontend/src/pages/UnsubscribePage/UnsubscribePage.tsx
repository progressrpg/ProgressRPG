import React, { useState } from "react";
import { Link, useParams } from "react-router";
import { unsubscribeFromReminders } from "../../api/reminders";
import Button from "../../components/Button/Button";

type Status = "idle" | "saving" | "done" | "error";

export default function UnsubscribePage(): React.ReactElement {
  const { token = "" } = useParams();
  const [status, setStatus] = useState<Status>("idle");

  // Only ever on a click, never on load: mail scanners open links.
  const handleUnsubscribe = async () => {
    setStatus("saving");
    try {
      await unsubscribeFromReminders(token);
      setStatus("done");
    } catch {
      setStatus("error");
    }
  };

  return (
    <div style={{ maxWidth: "720px", margin: "0 auto", padding: "2rem" }}>
      <h1>Reminder emails</h1>
      <div role="status">
        {status === "done" && (
          <p>
            Done. You won&apos;t get any more reminder emails. You can turn them back on in your{" "}
            <Link to="/account">account preferences</Link>.
          </p>
        )}
        {status === "error" && (
          <p>
            That didn&apos;t work. Please try again, or email{" "}
            <a href="mailto:support@progressrpg.com">support@progressrpg.com</a>.
          </p>
        )}
      </div>
      {status !== "done" && (
        <>
          <p>This turns off reminder emails only. Nothing else about your account changes.</p>
          <Button onClick={handleUnsubscribe} disabled={status === "saving"}>
            Turn off reminder emails
          </Button>
        </>
      )}
    </div>
  );
}
