export interface CardProps {
  invoiceId: string;
  amount: number;
}

export const InvoiceCard = (props: CardProps) => {
  return <div>{props.invoiceId}</div>;
};
