import { Schema, model } from 'mongoose';
const orderSchema = new Schema({ label: String, amount: Number }, { collection: 'OrderRows' });
export const Orders = model('Order', orderSchema);
export const Audits = model('Audit', orderSchema, 'AuditRows');
const receiptSchema = new Schema({ customer: String });
export const Receipts = model('Receipt', receiptSchema);
