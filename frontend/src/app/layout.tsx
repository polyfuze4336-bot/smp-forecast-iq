import type { Metadata } from "next";
import "./globals.css";
import { Nav } from "@/components/ui/Nav";

export const metadata: Metadata = {
  title: "SMP Forecast IQ — AI-Powered Energy Market Intelligence",
  description:
    "AI-powered Malaysia NEM System Marginal Price forecasting on Azure. Built for SMB energy buyers.",
  icons: { icon: "/favicon.ico" },
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body className="bg-slate-50 text-slate-900 antialiased min-h-screen">
        <Nav />
        <main>{children}</main>
      </body>
    </html>
  );
}

