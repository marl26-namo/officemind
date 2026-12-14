export const metadata = { title: "OfficeMind approval", robots: { index: false }, referrer: "no-referrer" };

export default function Layout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body style={{ fontFamily: "Arial, sans-serif", background: "#f5f6f8", color: "#1f2430", margin: 0, padding: 16 }}>
        <main style={{ background: "#fff", borderRadius: 12, padding: 24, maxWidth: 440, margin: "10vh auto" }}>
          {children}
        </main>
      </body>
    </html>
  );
}
