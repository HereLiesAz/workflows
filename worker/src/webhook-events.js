// GitHub repository webhooks accept webhook event names, not Actions workflow triggers.
// workflow_dispatch is a workflow trigger configured in the target repository; it is not
// a repository webhook event and makes GitHub reject the entire hook payload with HTTP 422.
const ACTIONS_ONLY_EVENTS = new Set(["workflow_dispatch"]);

export function webhookEvents(events) {
  return [...new Set((Array.isArray(events) ? events : [])
    .filter(event => typeof event === "string" && event.length > 0 && !ACTIONS_ONLY_EVENTS.has(event)))].sort();
}
