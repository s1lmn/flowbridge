import type { Metadata } from "next";
import "@fontsource-variable/manrope";
import "@fontsource-variable/jetbrains-mono";
import "./style.css";

export const metadata: Metadata = {
  title: "FlowBridge · Northline",
  description:
    "Локальная лаборатория доставки заказов. Повторы, сверка и наблюдаемость.",
  robots: { index: false, follow: false },
};
export default function Layout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="ru">
      <body>{children}</body>
    </html>
  );
}
