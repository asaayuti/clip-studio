import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "clip-studio local",
  description: "Control room lokal untuk pipeline clip-studio",
};

export default function RootLayout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="id">
      <body>{children}</body>
    </html>
  );
}
