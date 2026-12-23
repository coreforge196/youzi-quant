/** 页面标识与中文名称分离，重命名时保留已有书签。 */
import { selectedStrategy } from '@/strategy'
import { NotebookTabs, Radar, CalendarClock, Newspaper, Wallet, ChartNoAxesCombined, ChartCandlestick, ClipboardList, FlaskConical, Logs, ScanSearch, Settings2, SlidersHorizontal } from 'lucide-vue-next'

export const pages = {
  screener: { title: '策略选股', icon: ScanSearch },
  strength: { title: '强中择优', icon: ChartNoAxesCombined },
  picks: { title: '选股记录', icon: ClipboardList },
  tools: { title: '其他策略', icon: SlidersHorizontal },
  models: { title: '模型对照', icon: FlaskConical },
  researchTasks: { title: '研究任务', icon: CalendarClock },
  discovery: { title: '盘中发现', icon: Radar },
  filters: { title: '条件选股', icon: SlidersHorizontal },
  events: { title: '题材追踪', icon: Newspaper },
  review: { title: '盘后研判', icon: ChartNoAxesCombined },
  study: { title: '策略复盘', icon: NotebookTabs },
  paper: { title: '模拟盘', icon: Wallet },
  quotes: { title: '个股行情', icon: ChartCandlestick },
  records: { title: '回调记录', icon: ClipboardList },
  signals: { title: '历史信号', icon: FlaskConical },
  tasks: { title: '计划任务', icon: CalendarClock },
  logs: { title: '运行日志', icon: Logs },
  settings: { title: '系统设置', icon: Settings2 }
} as const
export type Page = keyof typeof pages

/** 主菜单按工作场景归并，子页继续使用原来的地址。 */
export const mainPages=['screener','paper','quotes','events','study','tasks','settings'] as const
export type MainPage=typeof mainPages[number]
export const toolTabs = [
  {page:'tools', title:'策略工具'}, {page:'strength',title:'强势研究'}, {page:'discovery', title:'盘中记录'}, {page:'records', title:'回调记录'}
] as const
export const sections:Partial<Record<MainPage,{page:Page,title:string}[]>>={
  screener:[{page:'screener',title:'最新信号'},{page:'picks',title:'选股记录'}],
  study:[{page:'study',title:'综合复盘'},{page:'review',title:'盘后研判'},{page:'models',title:'模型对照'},{page:'signals',title:'研究归档'}],
  tasks:[{page:'tasks',title:'日常任务'},{page:'researchTasks',title:'研究任务'},{page:'logs',title:'运行日志'}]
}
export function menuOf(page:Page):MainPage {
  if(page==='filters' || toolTabs.some(item => item.page === page)) return 'screener'
  return mainPages.find(key=>key===page || sections[key]?.some(item=>item.page===page)) ?? 'screener'
}

export function currentPage(hash = location.hash): Page {
  const [key, query] = hash.slice(1).split('?')
  if (key === 'paper' && new URLSearchParams(query).has('model')) return 'models'
  if ((key === 'screener' || key === 'tools') && selectedStrategy(hash) === 'strength') return 'strength'
  if (key === 'filters' || (key === 'screener' && selectedStrategy(hash) !== 'flow')) return 'tools'
  if (key === 'tools' && selectedStrategy(hash) === 'flow') return 'screener'
  return Object.hasOwn(pages, key) ? key as Page : 'screener'
}
