import { writable, readable, derived } from "svelte/store";

export const count = writable(0);
const clock = readable(new Date(), () => {});
export const doubled = derived(count, ($c) => $c * 2);

function makeLocal() {
  const temp = writable(1);
  return temp;
}
