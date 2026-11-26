import type { Metadata, Viewport } from "next";
import { Inter, JetBrains_Mono } from "next/font/google";
import "./globals.css";

const inter = Inter({ variable: "--font-inter", subsets: ["latin"], display: "swap" });
const mono = JetBrains_Mono({ variable: "--font-mono-jb", subsets: ["latin"], weight: ["400"], display: "swap" });

export const metadata: Metadata = {
  title: "Decision-Gated RAG · FinanceBench results",
  description:
    "Can a decision-only model replace LLM calls inside an agent? An agent that answers questions about SEC filings, gates its own evidence, and abstains when unsure, measured on FinanceBench with confidence intervals.",
  openGraph: {
    title: "Decision-Gated RAG · FinanceBench results",
    description: "A RAG agent over SEC filings that abstains when it is unsure. 75.7% accurate when it answers, measured on 99 locked test questions.",
    type: "website",
  },
};

export const viewport: Viewport = { themeColor: "#08090a", colorScheme: "dark" };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className={`${inter.variable} ${mono.variable}`}>
      <body>{children}</body>
    </html>
  );
}
