// No router library: path matching, like PayNest's App.jsx. /driver (default) and /console.
import ConsoleApp from './console/ConsoleApp'
import DriverApp from './driver/DriverApp'
import { MOCK } from './lib/env'

export default function App() {
  const path = window.location.pathname
  return (
    <>
      {MOCK && <div style={{ background: '#C98A1B', color: '#fff', fontSize: 12, textAlign: 'center', padding: '2px 0' }}>
        Demo mode: data recorded from the real engine on the 4 Aug 2026 snapshot (no backend)</div>}
      {path.startsWith('/console') ? <ConsoleApp /> : <DriverApp />}
    </>
  )
}
