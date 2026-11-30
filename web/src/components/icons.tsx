// Icons: Lucide (lucide-react, ISC; docs/design.md §2.2, D-047). Decorative: every icon sits
// next to a text label or inside a control with an accessible name, so all are aria-hidden.
// The names below are the app's vocabulary; pages import these, not Lucide directly.
import type { ComponentType, ReactElement, SVGProps } from 'react'
import {
  Activity,
  ArrowRight,
  BookOpen,
  Box,
  Check,
  CheckCheck,
  ChevronRight,
  CircleDot,
  CircleHelp,
  CircleMinus,
  CircleX,
  Clock,
  Copy,
  Download,
  FileText,
  Flag,
  FlaskConical,
  GitCompareArrows,
  Info,
  KeyRound,
  LayoutDashboard,
  ListChecks,
  Lock,
  Menu,
  Monitor,
  Moon,
  Pause,
  PanelLeftClose,
  PanelLeftOpen,
  Pencil,
  PencilLine,
  Play,
  Plus,
  Printer,
  Repeat,
  Rocket,
  Scale,
  Search,
  Sparkles,
  StepForward,
  Settings,
  Square,
  Sun,
  Target,
  TrendingUp,
  TriangleAlert,
  X,
} from 'lucide-react'

type P = SVGProps<SVGSVGElement>
type LucideLike = ComponentType<P & { size?: number | string; strokeWidth?: number | string }>

function wrap(C: LucideLike): (p: P) => ReactElement {
  const Wrapped = (p: P): ReactElement => (
    <C size={16} strokeWidth={1.75} aria-hidden="true" focusable="false" {...p} />
  )
  return Wrapped
}

export const CheckIcon = wrap(Check)
export const AlertIcon = wrap(TriangleAlert)
export const XIcon = wrap(CircleX)
export const CloseIcon = wrap(X)
export const MinusIcon = wrap(CircleMinus)
export const ClockIcon = wrap(Clock)
export const ScaleIcon = wrap(Scale)
export const RepeatIcon = wrap(Repeat)
export const RocketIcon = wrap(Rocket)
export const LockIcon = wrap(Lock)
export const FlaskIcon = wrap(FlaskConical)
export const BoxIcon = wrap(Box)
export const SunIcon = wrap(Sun)
export const MoonIcon = wrap(Moon)
export const MonitorIcon = wrap(Monitor)
export const KeyIcon = wrap(KeyRound)
export const DownloadIcon = wrap(Download)
export const CopyIcon = wrap(Copy)
export const PlusIcon = wrap(Plus)
export const FileIcon = wrap(FileText)
export const GearIcon = wrap(Settings)
export const FlagIcon = wrap(Flag)
export const HelpIcon = wrap(CircleHelp)
export const InfoIcon = wrap(Info)
export const PrintIcon = wrap(Printer)
export const EditIcon = wrap(Pencil)
// Shell and lifecycle
export const OverviewIcon = wrap(LayoutDashboard)
export const ExperimentsIcon = wrap(ListChecks)
export const OfflineOnlineIcon = wrap(GitCompareArrows)
export const SearchIcon = wrap(Search)
export const MenuIcon = wrap(Menu)
export const CollapseIcon = wrap(PanelLeftClose)
export const ExpandIcon = wrap(PanelLeftOpen)
export const ChevronIcon = wrap(ChevronRight)
export const ArrowIcon = wrap(ArrowRight)
export const BookIcon = wrap(BookOpen)
export const ActivityIcon = wrap(Activity)
export const DraftIcon = wrap(PencilLine)
export const RunningIcon = wrap(CircleDot)
export const PlayIcon = wrap(Play)
export const StoppedIcon = wrap(Square)
export const ConcludedIcon = wrap(CheckCheck)
export const PauseIcon = wrap(Pause)
export const StepIcon = wrap(StepForward)
export const SparkleIcon = wrap(Sparkles)
export const TrendIcon = wrap(TrendingUp)
export const TargetIcon = wrap(Target)
export const PlaygroundIcon = wrap(Target)

/** The brand mark. Its colors come from tokens (--logo, --logo-ink). */
export const Logo = (p: P): ReactElement => (
  <svg viewBox="0 0 32 32" aria-hidden="true" focusable="false" {...p}>
    <rect width="32" height="32" rx="8" fill="var(--logo)" />
    <path d="M9 23V9m0 14h14" stroke="var(--logo-ink)" strokeWidth="2.5" strokeLinecap="round" fill="none" />
    <path d="M13 18l4-5 3 3 4-6" fill="none" stroke="var(--logo-ink)" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" />
  </svg>
)
