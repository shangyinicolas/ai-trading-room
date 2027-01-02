/* Generated from backend/schema.py by npm run gen:types. Do not edit. */

export type Answer = string;
export type Question = string;
export type Core = string[];
export type Deletable = string[];
export type Description = string;
export type DisplayName = string;
export type Group = boolean;
export type Id = string;
export type Stage = string;
export type Bench = BenchRoleOut[];
export type CreatedAt = string;
export type MeetingId = string;
export type NextInvites = string[];
export type NotNeeded = string[];
export type Reason = string;
export type Summary = string;
export type Useful = string[];
export type History = ReviewOut[];
export type Kind = string;
export type Pins = string[];
export type Kinds = KindAttendanceOut[];
export type MaxAnalystInvites = number;
export type ClientMessage = SendMessage | CatchUp | ConfirmChange;
export type MeetingId1 = string | null;
export type Text = string;
export type Type = "message";
export type AfterSeq = number;
export type MeetingId2 = string;
export type Type1 = "catch_up";
export type Accept = boolean;
export type MeetingId3 = string;
export type SourceSeq = number;
export type Type2 = "confirm_change";
export type Applies1 =
  "immediate" | "next_meeting" | "next_tick" | "restart_backend" | "restart_broker" | "restart_guard";
export type Applies = Applies1[];
export type Configured = boolean;
export type Editable = boolean;
export type Path = string;
export type Reason1 = string;
export type Text1 = string;
export type Locked = LockedOut[];
export type Name = string;
export type Groups = ConfigGroupOut[];
export type McpServers = string[];
export type Models = string[];
export type RoleIds = string[];
export type Skills = string[];
export type StageKinds = string[];
export type IsSet = boolean;
export type Name1 = string;
export type Secrets = SecretStatusOut[];
export type Field = string;
export type Message = string;
export type Errors = FieldError[];
export type Changes = string[];
export type SavedAt = string;
export type VersionId = number;
export type DailyBudgetUsd = string | null;
export type Meetings = number;
export type CacheReadTokens = number;
export type Calls = number;
export type CostAud = string;
export type CostUsd = string;
export type InputTokens = number;
export type Meetings1 = number;
export type Model = string;
export type OutputTokens = number;
export type PerMeetingUsd = string;
export type Provider = string | null;
export type Models1 = ModelCostOut[];
export type MonthUsd = string;
export type MonthlyBudgetUsd = string | null;
export type CostUsd1 = string;
export type CurrentModel = string | null;
export type DisplayName1 = string;
export type Calls1 = number;
export type CostUsd2 = string;
export type Meetings2 = number;
export type Model1 = string;
export type PerMeetingUsd1 = string;
export type Provider1 = string | null;
export type Models2 = RoleModelCostOut[];
export type RoleId = string;
export type Roles = RoleCostOut[];
export type Since = string | null;
export type TodayUsd = string;
export type TotalAud = string;
export type TotalUsd = string;
export type CostWindow = "today" | "week" | "month" | "all";
export type At = string;
export type DecisionId = string | null;
export type MeetingId4 = string;
export type ParentSeq = number | null;
export type Sender = string;
export type Seq = number;
export type Symbol = string | null;
export type EventType =
  | "speech"
  | "tool_call"
  | "tool_result"
  | "status"
  | "decision"
  | "modification"
  | "user_message"
  | "countdown"
  | "order_status"
  | "absence"
  | "error"
  | "list_review"
  | "chart"
  | "invitation"
  | "data_status";
export type Field1 = string;
export type New = string;
export type Old = string;
export type Loosenings = Loosening[];
export type EndedAt = string | null;
export type Kind1 = string;
export type MeetingId5 = string;
export type StartedAt = string;
export type Status = string;
export type Symbols = string[];
export type Trigger = string;
export type EndedAt1 = string | null;
export type Kind2 = string;
export type LlmCostAud = string;
export type LlmCostUsd = string;
export type MeetingId6 = string;
export type StartedAt1 = string;
export type Status1 = string;
export type Symbols1 = string[];
export type Trigger1 = string;
export type Enabled = boolean;
export type FilterReason = string;
export type Category = "stock" | "macro" | "policy" | "earnings" | "calendar";
export type FetchedAt = string;
export type Headline = string;
export type ItemId = string;
export type Official = boolean;
export type PublishedAt = string;
export type Source = string;
export type Summary1 = string;
export type Symbols2 = string[];
export type Url = string | null;
export type PassedFilter = boolean;
export type AffectedSymbols = string[];
export type Direction = "bullish" | "bearish" | "neutral" | "unclear";
export type HeadlineLocal = string | null;
export type Reason2 = string;
export type Scope = "market" | "sector" | "symbol";
export type Score = number;
export type TriagedAt = string | null;
export type Urgency = "now" | "today" | "watch";
export type Items = StoredItem[];
export type AlertAction = "notified" | "meeting" | "heads_up" | "recorded";
export type AlertId = number | null;
export type At1 = string;
export type ItemId1 = string;
export type MeetingId7 = string | null;
export type Note = string;
export type Score1 = number;
export type Alerts = Alert[];
export type Enabled1 = boolean;
export type AffectedSymbols1 = string[];
export type ConsumedAt = string | null;
export type ConsumedByMeetingId = string | null;
export type CreatedAt1 = string;
export type Reason3 = string;
export type ReasonQueued =
  | "below_threshold"
  | "not_urgent"
  | "blocked_cooldown"
  | "blocked_cap"
  | "blocked_window"
  | "blocked_budget"
  | "check_declined"
  | "not_escalated";
export type Score2 = number;
export type Consumed = BriefingEntry[];
export type Enabled2 = boolean;
export type Waiting = BriefingEntry[];
export type Enabled3 = boolean;
export type ItemsSeen = number;
export type LastError = string | null;
export type MedianLatencyS = number | null;
export type Name2 = string;
export type NewestItemAt = string | null;
export type Note1 = string;
export type State = string;
export type Sources = SourceOut[];
export type Available = boolean;
export type CapitalUsd = string | null;
export type CashUsd = string | null;
export type AvgCostUsd = string | null;
export type IsCore = boolean;
export type MarketValueUsd = string | null;
export type MatchesFills = boolean;
export type PriceUsd = string | null;
export type Qty = string;
export type RealisedUsd = string;
export type Symbol1 = string;
export type TotalPct = string | null;
export type TotalUsd1 = string;
export type At2 = string;
export type PriceUsd1 = string;
export type Qty1 = string;
export type RealisedUsd1 = string | null;
export type Side = string;
export type Trades = TradeOut[];
export type UnrealisedPct = string | null;
export type UnrealisedUsd = string;
export type WeightPct = string | null;
export type Closed = SymbolPnlOut[];
export type CoreUsd = string | null;
export type EquityUsd = string | null;
export type Holdings = SymbolPnlOut[];
export type LlmCostUsd1 = string | null;
export type NetPct = string | null;
export type NetUsd = string | null;
export type RealisedUsd2 = string | null;
export type StocksUsd = string | null;
export type UnrealisedUsd1 = string | null;
export type IsCustom = boolean;
export type Key = string;
export type Text2 = string;
export type CurrentModel1 = string | null;
export type CurrentPrompt = string | null;
export type Description1 = string | null;
export type DisplayName2 = string | null;
export type Kind3 = string;
export type LessonText = string | null;
export type Model2 = string | null;
export type PromptText = string | null;
export type ProposalId = number;
export type Reason4 = string;
export type ReplacedText = string | null;
export type Result = string | null;
export type RoleId1 = string;
export type Status2 = string;
export type Available1 = boolean;
export type Pending = number;
export type Reason5 = string | null;
export type Error = string | null;
export type FinishedAt = string | null;
export type Headline1 = string | null;
export type Error1 = string | null;
export type MeetingId8 = string;
export type RoleId2 = string;
export type Speaker = string;
export type Text3 = string;
export type Turns = TurnOut[];
export type What = string;
export type Interviews = InterviewOut[];
export type Action = string;
export type LessonId = number;
export type RoleId3 = string;
export type Symbol2 = string | null;
export type Text4 = string;
export type LessonChanges = LessonChangeOut[];
export type Notes = string[];
export type Proposals = ProposalOut[];
export type ReflectionId = number;
export type StartedAt2 = string;
export type Status3 = string;
export type Summary2 = string | null;
export type Trigger2 = string;
export type Reflections = ReflectionOut[];
export type DisplayName3 = string;
export type CreatedAt2 = string;
export type LessonId1 = number;
export type Text5 = string;
export type Lessons = LessonOut[];
export type Limit = number;
export type PromptChars = number;
export type RoleId4 = string;
export type Roles1 = RoleLessonsOut[];
export type Running = boolean;
export type CreatedAt3 = string;
export type LessonId2 = number;
export type Symbol3 = string;
export type Text6 = string;
export type SymbolLessons = SymbolLessonOut[];
export type DisplayName4 = string;
export type Id1 = string;
export type Kind4 = string;
export type McpServers1 = string[];
export type Model3 = string | null;
export type Skills1 = string[];
export type Roles2 = RoleOut[];
export type ConfirmLoosening = boolean;
export type ConfirmLoosening1 = boolean;
export type Roles3 = string[];
export type Text7 = string;
export type MeetingId9 = string | null;
export type Reason6 = string | null;
export type Status4 = string;
export type ServerMessage = Snapshot | EventMessage | CatchUpReply | ManagerAnswer | ErrorMessage;
export type LastSeq = number;
export type MeetingId10 = string;
export type Running1 = RunningMeeting[];
export type Type3 = "snapshot";
export type Type4 = "event";
export type Events = Event[];
export type MeetingId11 = string;
export type Type5 = "catch_up";
export type Answer1 = string;
export type Type6 = "manager_answer";
export type Message1 = string;
export type Type7 = "error";
export type Kind5 = string;
/**
 * @maxItems 10
 */
export type Symbols3 =
  | []
  | [string]
  | [string, string]
  | [string, string, string]
  | [string, string, string, string]
  | [string, string, string, string, string]
  | [string, string, string, string, string, string]
  | [string, string, string, string, string, string, string]
  | [string, string, string, string, string, string, string, string]
  | [string, string, string, string, string, string, string, string, string]
  | [string, string, string, string, string, string, string, string, string, string];
export type MeetingId12 = string;
export type ReflectionId1 = number;
export type ComputedAt = string;
export type CostBps = number;
export type DemoteHitRate = number;
export type HitHorizonDays = number;
export type MinEntries = number;
export type MinLiveDays = number;
export type PriceSource = string;
export type SkippedSymbols = string[];
export type AvgExposure = number | null;
export type Days = number;
export type End = string | null;
export type Entries = number;
export type HitRate = number | null;
export type Hits = number;
export type Matured = number;
export type MaxDrawdown = number | null;
export type PoolReturn = number | null;
export type Score3 = number | null;
export type SpyReturn = number | null;
export type Start = string | null;
export type TotalReturn = number | null;
export type Differs = string;
export type Id2 = string;
export type LiveSince = string;
export type Name3 = string;
export type Author = string;
export type Title = string;
export type Url1 = string;
export type Style = "trend" | "breakout" | "momentum" | "mean_reversion";
export type Summary3 = string;
export type Rank = number;
export type RankedOn = string;
export type Status5 = "trial" | "active" | "demoted";
export type Strategies = StrategyRecord[];
export type Symbols4 = string[];
export type Broker = string | null;
export type CashUsd1 = string | null;
export type EffectiveEquityUsd = string | null;
export type EquityUsd1 = string | null;
export type LlmCostAud1 = string;
export type LlmCostUsd2 = string;
export type NetPnlPct = string | null;
export type NetPnlUsd = string | null;
export type ComputedAt1 = string;
export type FirstEntryDay = string | null;
export type Horizons = number[];
export type LastEntryDay = string | null;
export type MinSample = number;
export type PriceSource1 = string;
export type Calls2 = number;
export type Directional = number;
export type Enough = boolean;
export type HitHigh = number | null;
export type HitLow = number | null;
export type HitRate1 = number | null;
export type Hits1 = number;
export type HorizonDays = number;
export type Ic = number | null;
export type Matured1 = number;
export type MeanBearRel = number | null;
export type MeanBullRel = number | null;
export type Spread = number | null;
export type Horizons1 = HorizonStats[];
export type Kind6 = string;
export type RoleId5 = string;
export type Calls3 = number;
export type Horizons2 = HorizonStats[];
export type EntryDay = string;
export type Label = string;
export type MadeAt = string;
export type MeetingId13 = string;
export type Relative = (number | null)[];
export type Returns = (number | null)[];
export type Signal = number;
export type Status6 = string[];
export type Outcomes = CallOutcome[];
export type Symbol4 = string;
export type Symbols5 = SymbolRecord[];
export type Roles4 = RoleRecord[];
export type SkippedSymbols1 = string[];
export type Breadth = number | null;
export type Action1 = "add" | "remove";
export type ChangeId = number;
export type CreatedAt4 = string;
export type Reason7 = string;
export type Source1 = string;
export type Symbol5 = string;
export type Undoable = boolean;
export type Changes1 = ListChangeOut[];
export type Held = boolean;
export type Kind7 = "etf" | "stock" | "other";
export type Reason8 = string;
export type Sector = string | null;
export type Symbol6 = string;
export type Entries1 = ListEntryOut[];
export type SchedulerOn = boolean;
export type SeededAt = string | null;

/**
 * Not sent anywhere: a root that names every type the page uses.
 */
export interface WebApi {
  answer: AskOut;
  ask: AskIn;
  attendance: AttendanceOut;
  client_message: ClientMessage;
  config: ConfigOverviewOut;
  config_errors: ConfigErrorsOut;
  config_version: ConfigVersionOut;
  costs: CostsOut;
  event: Event;
  kind_attendance: KindAttendanceOut;
  loosening: LooseningOut;
  meeting: MeetingOut;
  meeting_detail: MeetingDetailOut;
  news: NewsListOut;
  news_alerts: AlertListOut;
  news_briefing: BriefingOut;
  news_sources: SourcesOut;
  portfolio: PortfolioOut;
  prompt: PromptOut;
  proposal: ProposalOut;
  reflections: ReflectionsOut;
  roles: RolesOut;
  rollback: RollbackIn;
  save_config: ConfigSaveIn;
  save_pins: PinsIn;
  save_prompt: PromptIn;
  schedule_today: ScheduleTodayOut;
  server_message: ServerMessage;
  start_meeting: StartMeetingIn;
  started_meeting: StartMeetingOut;
  started_reflection: StartedReflectionOut;
  strategies: StrategiesOut;
  summary: SummaryOut;
  track_record: TrackRecordOut;
  watchlist: WatchlistOut;
}
export interface AskOut {
  answer: Answer;
}
export interface AskIn {
  question: Question;
}
export interface AttendanceOut {
  core: Core;
  deletable: Deletable;
  kinds: Kinds;
  max_analyst_invites: MaxAnalystInvites;
}
export interface KindAttendanceOut {
  bench: Bench;
  history: History;
  kind: Kind;
  pins: Pins;
  review: ReviewOut | null;
}
export interface BenchRoleOut {
  description: Description;
  display_name: DisplayName;
  group: Group;
  id: Id;
  stage: Stage;
}
export interface ReviewOut {
  created_at: CreatedAt;
  meeting_id: MeetingId;
  next_invites: NextInvites;
  not_needed: NotNeeded;
  reason: Reason;
  summary: Summary;
  useful: Useful;
}
/**
 * The user's message; with no meeting id it is a question for the Manager.
 */
export interface SendMessage {
  meeting_id: MeetingId1;
  text: Text;
  type: Type;
}
/**
 * Ask for every event of a meeting after ``after_seq`` (reconnects).
 */
export interface CatchUp {
  after_seq: AfterSeq;
  meeting_id: MeetingId2;
  type: Type1;
}
/**
 * The user's Confirm or Dismiss on a change that adds risk.
 */
export interface ConfirmChange {
  accept: Accept;
  meeting_id: MeetingId3;
  source_seq: SourceSeq;
  type: Type2;
}
export interface ConfigOverviewOut {
  groups: Groups;
  options: ConfigOptionsOut;
  secrets: Secrets;
}
export interface ConfigGroupOut {
  applies: Applies;
  configured: Configured;
  editable: Editable;
  json_schema: JsonSchema;
  key_applies: KeyApplies;
  locked: Locked;
  name: Name;
  values: Values;
}
export interface JsonSchema {
  [k: string]: unknown;
}
export interface KeyApplies {
  [k: string]: Applies1;
}
export interface LockedOut {
  path: Path;
  reason: Reason1;
  text: Text1;
}
export interface Values {
  [k: string]: unknown;
}
export interface ConfigOptionsOut {
  mcp_servers: McpServers;
  model_providers: ModelProviders;
  models: Models;
  role_ids: RoleIds;
  skills: Skills;
  stage_kinds: StageKinds;
}
export interface ModelProviders {
  [k: string]: string;
}
export interface SecretStatusOut {
  is_set: IsSet;
  name: Name1;
}
export interface ConfigErrorsOut {
  errors: Errors;
}
export interface FieldError {
  field: Field;
  message: Message;
}
export interface ConfigVersionOut {
  changes: Changes;
  saved_at: SavedAt;
  version_id: VersionId;
}
export interface CostsOut {
  daily_budget_usd: DailyBudgetUsd;
  meetings: Meetings;
  models: Models1;
  month_usd: MonthUsd;
  monthly_budget_usd: MonthlyBudgetUsd;
  roles: Roles;
  since: Since;
  today_usd: TodayUsd;
  total_aud: TotalAud;
  total_usd: TotalUsd;
  window: CostWindow;
}
export interface ModelCostOut {
  cache_read_tokens: CacheReadTokens;
  calls: Calls;
  cost_aud: CostAud;
  cost_usd: CostUsd;
  input_tokens: InputTokens;
  meetings: Meetings1;
  model: Model;
  output_tokens: OutputTokens;
  per_meeting_usd: PerMeetingUsd;
  provider: Provider;
}
export interface RoleCostOut {
  cost_usd: CostUsd1;
  current_model: CurrentModel;
  display_name: DisplayName1;
  models: Models2;
  role_id: RoleId;
}
export interface RoleModelCostOut {
  calls: Calls1;
  cost_usd: CostUsd2;
  meetings: Meetings2;
  model: Model1;
  per_meeting_usd: PerMeetingUsd1;
  provider: Provider1;
}
export interface Event {
  at: At;
  content: Content;
  decision_id: DecisionId;
  meeting_id: MeetingId4;
  parent_seq: ParentSeq;
  sender: Sender;
  seq: Seq;
  symbol: Symbol;
  type: EventType;
}
export interface Content {
  [k: string]: unknown;
}
export interface LooseningOut {
  loosenings: Loosenings;
}
export interface Loosening {
  field: Field1;
  new: New;
  old: Old;
}
export interface MeetingOut {
  ended_at: EndedAt;
  kind: Kind1;
  meeting_id: MeetingId5;
  started_at: StartedAt;
  status: Status;
  symbols: Symbols;
  trigger: Trigger;
}
export interface MeetingDetailOut {
  ended_at: EndedAt1;
  kind: Kind2;
  llm_cost_aud: LlmCostAud;
  llm_cost_usd: LlmCostUsd;
  meeting_id: MeetingId6;
  started_at: StartedAt1;
  status: Status1;
  symbols: Symbols1;
  trigger: Trigger1;
}
export interface NewsListOut {
  enabled: Enabled;
  items: Items;
}
/**
 * An item as read back from the store, with its verdict if it has one.
 */
export interface StoredItem {
  filter_reason: FilterReason;
  item: NewsItem;
  passed_filter: PassedFilter;
  verdict?: Verdict | null;
}
export interface NewsItem {
  category: Category;
  fetched_at: FetchedAt;
  headline: Headline;
  item_id: ItemId;
  official?: Official;
  published_at: PublishedAt;
  source: Source;
  summary?: Summary1;
  symbols?: Symbols2;
  url?: Url;
}
/**
 * One item's triage result, from the model or from the fail-safe rules.
 */
export interface Verdict {
  affected_symbols?: AffectedSymbols;
  direction: Direction;
  headline_local?: HeadlineLocal;
  origin?: "llm" | "rule";
  reason?: Reason2;
  scope: Scope;
  score: Score;
  triaged_at?: TriagedAt;
  urgency: Urgency;
}
export interface AlertListOut {
  alerts: Alerts;
  enabled: Enabled1;
  items: Items1;
}
export interface Alert {
  action: AlertAction;
  alert_id?: AlertId;
  at: At1;
  item_id: ItemId1;
  meeting_id?: MeetingId7;
  note: Note;
  score: Score1;
}
export interface Items1 {
  [k: string]: StoredItem;
}
export interface BriefingOut {
  consumed: Consumed;
  enabled: Enabled2;
  waiting: Waiting;
}
/**
 * One queued item: the item, its verdict as copied when it was queued, and
 * which meeting (if any) has shown it.
 */
export interface BriefingEntry {
  affected_symbols?: AffectedSymbols1;
  consumed_at?: ConsumedAt;
  consumed_by_meeting_id?: ConsumedByMeetingId;
  created_at: CreatedAt1;
  direction: Direction;
  item: NewsItem;
  reason?: Reason3;
  reason_queued: ReasonQueued;
  scope: Scope;
  score: Score2;
  urgency: Urgency;
}
export interface SourcesOut {
  enabled: Enabled3;
  sources: Sources;
}
export interface SourceOut {
  items_seen: ItemsSeen;
  last_error: LastError;
  median_latency_s: MedianLatencyS;
  name: Name2;
  newest_item_at: NewestItemAt;
  note: Note1;
  state: State;
}
export interface PortfolioOut {
  available: Available;
  capital_usd?: CapitalUsd;
  cash_usd?: CashUsd;
  closed: Closed;
  core_usd?: CoreUsd;
  equity_usd?: EquityUsd;
  holdings: Holdings;
  llm_cost_usd?: LlmCostUsd1;
  net_pct?: NetPct;
  net_usd?: NetUsd;
  realised_usd?: RealisedUsd2;
  stocks_usd?: StocksUsd;
  unrealised_usd?: UnrealisedUsd1;
}
export interface SymbolPnlOut {
  avg_cost_usd: AvgCostUsd;
  is_core: IsCore;
  market_value_usd: MarketValueUsd;
  matches_fills: MatchesFills;
  price_usd: PriceUsd;
  qty: Qty;
  realised_usd: RealisedUsd;
  symbol: Symbol1;
  total_pct: TotalPct;
  total_usd: TotalUsd1;
  trades: Trades;
  unrealised_pct: UnrealisedPct;
  unrealised_usd: UnrealisedUsd;
  weight_pct: WeightPct;
}
export interface TradeOut {
  at: At2;
  price_usd: PriceUsd1;
  qty: Qty1;
  realised_usd: RealisedUsd1;
  side: Side;
}
export interface PromptOut {
  is_custom: IsCustom;
  key: Key;
  text: Text2;
}
export interface ProposalOut {
  current_model?: CurrentModel1;
  current_prompt?: CurrentPrompt;
  description?: Description1;
  display_name?: DisplayName2;
  kind: Kind3;
  lesson_text?: LessonText;
  model?: Model2;
  prompt_text?: PromptText;
  proposal_id: ProposalId;
  reason: Reason4;
  replaced_text?: ReplacedText;
  result: Result;
  role_id: RoleId1;
  status: Status2;
}
export interface ReflectionsOut {
  available: Available1;
  pending: Pending;
  reason: Reason5;
  reflections: Reflections;
  roles: Roles1;
  running: Running;
  symbol_lessons: SymbolLessons;
}
export interface ReflectionOut {
  error: Error;
  finished_at: FinishedAt;
  headline: Headline1;
  interviews: Interviews;
  lesson_changes: LessonChanges;
  notes: Notes;
  proposals: Proposals;
  reflection_id: ReflectionId;
  started_at: StartedAt2;
  status: Status3;
  summary: Summary2;
  trigger: Trigger2;
}
export interface InterviewOut {
  error?: Error1;
  meeting_id: MeetingId8;
  role_id: RoleId2;
  turns: Turns;
  what?: What;
}
export interface TurnOut {
  speaker: Speaker;
  text: Text3;
}
export interface LessonChangeOut {
  action: Action;
  lesson_id: LessonId;
  role_id: RoleId3;
  symbol?: Symbol2;
  text: Text4;
}
export interface RoleLessonsOut {
  display_name: DisplayName3;
  lessons: Lessons;
  limit: Limit;
  prompt_chars: PromptChars;
  role_id: RoleId4;
}
export interface LessonOut {
  created_at: CreatedAt2;
  lesson_id: LessonId1;
  text: Text5;
}
export interface SymbolLessonOut {
  created_at: CreatedAt3;
  lesson_id: LessonId2;
  symbol: Symbol3;
  text: Text6;
}
export interface RolesOut {
  meetings: Meetings3;
  roles: Roles2;
}
export interface Meetings3 {
  [k: string]: string[];
}
export interface RoleOut {
  display_name: DisplayName4;
  id: Id1;
  kind: Kind4;
  mcp_servers: McpServers1;
  model: Model3;
  skills: Skills1;
}
export interface RollbackIn {
  confirm_loosening?: ConfirmLoosening;
}
export interface ConfigSaveIn {
  confirm_loosening?: ConfirmLoosening1;
  values: Values1;
}
export interface Values1 {
  [k: string]: unknown;
}
export interface PinsIn {
  roles: Roles3;
}
export interface PromptIn {
  text: Text7;
}
export interface ScheduleTodayOut {
  premarket: PremarketJobOut | null;
}
export interface PremarketJobOut {
  meeting_id: MeetingId9;
  reason: Reason6;
  status: Status4;
}
export interface Snapshot {
  running: Running1;
  type: Type3;
}
export interface RunningMeeting {
  last_seq: LastSeq;
  meeting_id: MeetingId10;
}
export interface EventMessage {
  event: Event;
  type: Type4;
}
export interface CatchUpReply {
  events: Events;
  meeting_id: MeetingId11;
  type: Type5;
}
export interface ManagerAnswer {
  answer: Answer1;
  type: Type6;
}
export interface ErrorMessage {
  message: Message1;
  type: Type7;
}
export interface StartMeetingIn {
  kind: Kind5;
  symbols?: Symbols3;
}
export interface StartMeetingOut {
  meeting_id: MeetingId12;
}
export interface StartedReflectionOut {
  reflection_id: ReflectionId1;
}
export interface StrategiesOut {
  snapshot: StrategyLabSnapshot | null;
}
export interface StrategyLabSnapshot {
  computed_at: ComputedAt;
  cost_bps: CostBps;
  demote_hit_rate: DemoteHitRate;
  hit_horizon_days: HitHorizonDays;
  min_entries: MinEntries;
  min_live_days: MinLiveDays;
  price_source: PriceSource;
  skipped_symbols: SkippedSymbols;
  strategies: Strategies;
  symbols: Symbols4;
}
export interface StrategyRecord {
  backtest: WindowStats;
  info: StrategyInfo;
  live: WindowStats;
  rank: Rank;
  ranked_on: RankedOn;
  status: Status5;
}
export interface WindowStats {
  avg_exposure: AvgExposure;
  days: Days;
  end: End;
  entries: Entries;
  hit_rate: HitRate;
  hits: Hits;
  matured: Matured;
  max_drawdown: MaxDrawdown;
  pool_return: PoolReturn;
  score: Score3;
  spy_return: SpyReturn;
  start: Start;
  total_return: TotalReturn;
}
export interface StrategyInfo {
  differs: Differs;
  id: Id2;
  live_since: LiveSince;
  name: Name3;
  params: Params;
  source: SourceInfo;
  style: Style;
  summary: Summary3;
}
export interface Params {
  [k: string]: number;
}
export interface SourceInfo {
  author: Author;
  title: Title;
  url: Url1;
}
export interface SummaryOut {
  broker: Broker;
  cash_usd: CashUsd1;
  effective_equity_usd: EffectiveEquityUsd;
  equity_usd: EquityUsd1;
  llm_cost_aud: LlmCostAud1;
  llm_cost_usd: LlmCostUsd2;
  net_pnl_pct?: NetPnlPct;
  net_pnl_usd?: NetPnlUsd;
}
export interface TrackRecordOut {
  record: TrackRecord | null;
}
export interface TrackRecord {
  computed_at: ComputedAt1;
  first_entry_day?: FirstEntryDay;
  horizons: Horizons;
  last_entry_day?: LastEntryDay;
  min_sample: MinSample;
  price_source: PriceSource1;
  roles: Roles4;
  skipped_symbols: SkippedSymbols1;
}
export interface RoleRecord {
  calls: Calls2;
  horizons: Horizons1;
  kind: Kind6;
  role_id: RoleId5;
  symbols: Symbols5;
}
export interface HorizonStats {
  directional: Directional;
  enough: Enough;
  hit_high?: HitHigh;
  hit_low?: HitLow;
  hit_rate: HitRate1;
  hits: Hits1;
  horizon_days: HorizonDays;
  ic: Ic;
  matured: Matured1;
  mean_bear_rel: MeanBearRel;
  mean_bull_rel: MeanBullRel;
  spread: Spread;
}
export interface SymbolRecord {
  calls: Calls3;
  horizons: Horizons2;
  outcomes: Outcomes;
  symbol: Symbol4;
}
export interface CallOutcome {
  entry_day: EntryDay;
  label: Label;
  made_at: MadeAt;
  meeting_id: MeetingId13;
  relative: Relative;
  returns: Returns;
  signal: Signal;
  status?: Status6;
}
export interface WatchlistOut {
  breadth: Breadth;
  changes: Changes1;
  entries: Entries1;
  scheduler_on: SchedulerOn;
  seeded_at: SeededAt;
}
export interface ListChangeOut {
  action: Action1;
  change_id: ChangeId;
  created_at: CreatedAt4;
  reason: Reason7;
  source: Source1;
  symbol: Symbol5;
  undoable: Undoable;
}
export interface ListEntryOut {
  held: Held;
  kind: Kind7;
  reason: Reason8;
  sector: Sector;
  symbol: Symbol6;
}
