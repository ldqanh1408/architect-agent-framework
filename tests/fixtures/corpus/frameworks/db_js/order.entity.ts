import { Entity, Column, PrimaryGeneratedColumn, CreateDateColumn } from 'typeorm';

@Entity({ name: 'Orders' })
export class Order {
  @PrimaryGeneratedColumn() id!: number;
  @Column('varchar', { name: 'Customer' }) customer!: string;
  @CreateDateColumn() created!: Date;
  temporary!: boolean;
}

@Entity()
class Receipt {
  @Column() amount!: number;
}

@Entity('Invoices')
class Invoice {
  @Column() label!: string;
}
