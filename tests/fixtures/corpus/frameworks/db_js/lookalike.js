const Sequelize = require('other-library');
const db = new Sequelize('test');
db.define('Fake', { value: String }, { tableName: 'Fake' });
const { model, Schema } = require('different-orm');
const schema = new Schema({ value: String }, { collection: 'Fake' });
model('Fake', schema);
