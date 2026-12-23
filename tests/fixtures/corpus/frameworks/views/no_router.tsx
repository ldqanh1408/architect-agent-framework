import { helper } from "other-lib";

export const r1 = createBrowserRouter([{ path: "/fake" }]);
export const r2 = createRouter({ routes: [{ path: "/fake" }] });
export const r3 = provideRouter([{ path: "fake" }]);
export const r4 = route("fake", "./fake.tsx");
export const s1 = defineStore("fake", {});
export const s2 = writable(0);

export function Comp(other: any) {
  other.when("/fake", {});
  other.state("fake", { url: "/fake" });
  return <Route path="/fake" />;
}
