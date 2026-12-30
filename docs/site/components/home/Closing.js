import Link from 'next/link';
import GitHubIcon from '../GitHubIcon';
import s from '../../styles/home.module.css';

// The glow follows the pointer.
const follow = (event) => {
  const box = event.currentTarget.getBoundingClientRect();
  event.currentTarget.style.setProperty('--x', `${event.clientX - box.left}px`);
  event.currentTarget.style.setProperty('--y', `${event.clientY - box.top}px`);
};

export default function Closing({ title, children, href, action }) {
  return (
    <section className={s.close} onPointerMove={follow}>
      <h2>{title}</h2>
      <p>{children}</p>
      <div className={s.closeActions}>
        <Link href={href}>{action}</Link>
        <a href="https://github.com/Sehastrajit-S/Luna" target="_blank" rel="noopener noreferrer"><GitHubIcon />Star on GitHub</a>
      </div>
    </section>
  );
}
