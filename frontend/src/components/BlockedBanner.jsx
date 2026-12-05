export default function BlockedBanner({ text }) {
  return (
    <div className="mt-2.5 rounded-md border border-err bg-err/10 px-3 py-2.5 text-[12.5px] text-err">
      {text}
    </div>
  );
}
