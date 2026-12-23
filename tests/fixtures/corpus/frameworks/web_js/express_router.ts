import { Router } from "express";
import { PATHS } from "./paths";

export const router: Router = Router();

router.delete("/carts/:id", removeCart);
router.patch(PATHS.cart, updateCart);
router.get(["/a", "/b"], listBoth);
