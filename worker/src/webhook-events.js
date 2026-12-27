// GitHub repository webhooks accept webhook event names, not Actions workflow triggers.
// workflow_dispatch is a workflow trigger configured in the target repository; it is not
// a repository webhook event and makes GitHub reject the entire hook payload with HTTP 422.
// repository_dispatch is the same: repository webhooks cannot subscribe to it (only GitHub App
// webhooks can). HereLiesAz/azphalt, the only repository whose workflows listed it, failed hook
// registration with HTTP 422 on every sync until it was dropped here.
const ACTIONS_ONLY_EVENTS = new Set(["workflow_dispatch", "repository_dispatch"]);

export function webhookEvents(events) {
  return [...new Set((Array.isArray(events) ? events : [])
    .filter(event => typeof event === "string" && event.length > 0 && !ACTIONS_ONLY_EVENTS.has(event)))].sort();
}
