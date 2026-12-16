// The values the console keeps in the session: which view is open, which row
// is selected and which desktop tab is shown, so a reload or a reconnect
// returns the reader to the same place. Nothing read from the server is kept
// here. The tab is kept under a shape tag (the engine's Shaped<T>, written
// out: the contract imports nothing); a value that is not a built tab reads
// as the Overview.
export type ConsoleView = 'overview' | 'care' | 'operation' | 'receipts' | 'context' | 'pending'
// The console core's built tabs (TABS in hooks/core.ts); register.tsx checks they agree.
export type ConsoleTab = 'overview' | 'sites' | 'care' | 'changes' | 'recovery' | 'server' | 'receipts'

declare module 'claude-code' {
  interface PluginState {
    'siteworthy-console': { view: ConsoleView; row: number; tab: { shape: string; value: ConsoleTab } }
  }
}

// Bounded retained evidence only. These fields grant no execution authority.
export type ApprovalView = {
  operation_id: string
  identity: { agency: string; installation: string; server: string; site: string }
  plan_digest: string
  status: string
  plan_state: string
  review_state: string
  approval_state: string
  consumption: string
  signature_verification: string
  revocation_verification: string
  reason: string
  notice: string
  risk?: { score: number; level: 'low' | 'medium' | 'high'; explanation: string }
}
