import PanelShell from '@/components/PanelShell'

export const metadata = { title: 'Panel', robots: { index: false } }

export default function Layout({ children }: { children: React.ReactNode }) {
  return <PanelShell>{children}</PanelShell>
}
