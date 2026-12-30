const paths = {
  user: 'M16 8a4 4 0 1 1-8 0 4 4 0 0 1 8 0ZM4 21a8 7 0 1 1 16 0',
  down: 'M6 9l6 6 6-6',
  search: 'M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 1 1 15 0ZM16 16l5 5',
  check: 'M5 12l5 5 9-10',
  sidebar: 'M5 4h14a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2ZM9 4v16',
  pet: 'M8 13c2-4 6-4 8 0l3 4c2 4-2 6-5 4q-2-1-4 0c-3 2-7 0-5-4ZM4 7a2 2.5 0 1 1-.01 0M9 2a2 2.5 0 1 1-.01 0M15 2a2 2.5 0 1 1-.01 0M20 7a2 2.5 0 1 1-.01 0',
  chat: 'M21 11.5a9 9 0 0 1-9 9c-1.4 0-2.7-.3-4-.9L3 21l1.4-5A9 9 0 1 1 21 11.5ZM8 10h8m-8 4h5',
  new: 'M12 5H6a3 3 0 0 0-3 3v10a3 3 0 0 0 3 3h10a3 3 0 0 0 3-3v-6 M17 4l3 3 M9 15l1-4 8-8a2.1 2.1 0 0 1 3 3l-8 8-4 1Z',
  documents: 'M3 17V6a2 2 0 0 1 2-2h5l2 3h6a2 2 0 0 1 2 2v1M3 18l2-7h17l-2.3 8H4a1 1 0 0 1-1-1Z',
  support: 'M3 14v-2a9 9 0 0 1 18 0v5a4 4 0 0 1-4 4h-4M5 12h2v6H5a2 2 0 0 1-2-2v-2a2 2 0 0 1 2-2Zm14 0h-2v6h2a2 2 0 0 0 2-2v-2a2 2 0 0 0-2-2Z',
  diagonal: 'M6 18 18 6M6 6h12v12',
  send: 'M3 5c-.5-1.9 1.3-3.1 3-2.2l15 7.5c1.5.8 1.5 2.6 0 3.4L6 21.2c-1.7.9-3.5-.3-3-2.2l1.5-5.6 10-1.4-10-1.4L3 5Z',
  lock: 'M7 10V7a5 5 0 0 1 10 0v3M6 10h12a2 2 0 0 1 2 2v7a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2v-7a2 2 0 0 1 2-2ZM12 14v3',
  close: 'M6 6l12 12M18 6 6 18',
}

export function Icon({ name }: { name: keyof typeof paths }) {
  const solid = name === 'send'
  return (
    <svg aria-hidden="true" viewBox="0 0 24 24" width="20" height="20"
      fill={solid ? 'currentColor' : 'none'} stroke="currentColor"
      strokeWidth={solid ? 1 : 1.8} strokeLinecap="round" strokeLinejoin="round">
      <path d={paths[name]} />
    </svg>
  )
}
