const { Sequelize, Model } = require('sequelize');
const db = new Sequelize('test');
db.define('Job', { ref: { type: String, field: 'Reference' }, amount: Number }, { tableName: 'Jobs' });
db.define('Audit', { createdAt: Date }, { tableName: 'AuditRows', underscored: true });
db.define('Purchase', { label: String });
class Delivery extends Model {}
Delivery.init({ postalCode: String }, { sequelize: db, freezeTableName: true });
class Return extends Model {}
Return.init({ amount: Number }, { sequelize: db, freezeTableName: true, modelName: 'ReturnCase' });
const unrelated = custom();
unrelated.define('Fake', {}, { tableName: 'Fake' });
