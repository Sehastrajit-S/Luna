import { useEffect, useRef, useState } from 'react';

// True while the element is on screen.
export default function useSeen(threshold = 0.3) {
  const ref = useRef(null);
  const [seen, setSeen] = useState(false);
  useEffect(() => {
    const watcher = new IntersectionObserver(([entry]) => setSeen(entry.isIntersecting), { threshold });
    watcher.observe(ref.current);
    return () => watcher.disconnect();
  }, [threshold]);
  return [ref, seen];
}
