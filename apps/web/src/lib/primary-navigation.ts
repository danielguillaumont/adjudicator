/**
 * Primary destinations. A destination is added only when its feature exists
 * (design system §14). Themed names always carry a plain description.
 */
export const destinations = {
  overview: { href: "/", label: "Overview", description: "Posture at a glance" },
} as const;

export type Destination = keyof typeof destinations;

export const navigationGroups: { label: string; items: Destination[] }[] = [
  { label: "Evidence", items: ["overview"] },
];

function under(pathname: string, href: string): boolean {
  return pathname === href || pathname.startsWith(`${href}/`);
}

export function activeDestination(pathname: string): Destination | null {
  if (pathname === "/") return "overview";
  for (const [key, item] of Object.entries(destinations)) {
    if (item.href !== "/" && under(pathname, item.href)) return key as Destination;
  }
  return null;
}
