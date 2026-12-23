import { createBrowserRouter, Route, Routes } from "react-router-dom";

const dynPath = getPath();
export const router = createBrowserRouter([
  {
    path: "/orders",
    element: <Orders />,
    children: [
      { index: true, element: <OrderList /> },
      { path: ":id", element: <OrderDetail /> },
      { path: dynPath, element: <Dyn /> },
    ],
  },
]);

export function App() {
  return (
    <Routes>
      <Route path="/admin" element={<Admin />}>
        <Route index element={<Dash />} />
        <Route path="users" element={<Users />} />
        <Route path={dynPath} element={<Dyn />} />
      </Route>
    </Routes>
  );
}
