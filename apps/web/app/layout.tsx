import './globals.css';
import Link from 'next/link';
import {FlaskConical,Network,UserRound,Users} from 'lucide-react';

export const metadata={title:'Lattice — human network terminal',description:'A permission-aware human discovery network'};
const nav=[['/','Broker',Network],['/introductions','Connections',Users],['/me','Me',UserRound],['/ai-lab','AI Lab',FlaskConical]] as const;

export default function Layout({children}:{children:React.ReactNode}){
  return <html lang="en"><body>
    <header className="topbar">
      <Link href="/" className="brand"><span className="brand-mark">λ</span><span>lattice</span><small>human_network_os</small></Link>
      <nav>{nav.map(([href,label,Icon])=><Link key={href} href={href}><Icon size={15}/><span className="hidden sm:inline">{label}</span></Link>)}</nav>
      <div className="system-state"><span className="status-dot"/>dev://alice</div>
    </header>
    <main>{children}</main>
  </body></html>;
}
