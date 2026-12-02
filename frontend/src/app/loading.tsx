// Shown straight away while a page's own code and data load, so a slow
// connection never leaves a blank screen. The same message and markup as
// the pages' own loading states, so nothing jumps when one replaces the other.
export default function Loading() {
  return (
    <main className="flex flex-1 items-center justify-center px-4 py-12">
      <p role="status">Loading...</p>
    </main>
  );
}
