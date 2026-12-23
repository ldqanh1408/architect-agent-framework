CREATE TABLE [dbo].[Orders] (
  [Id] int,
  [Status] nvarchar(10) CHECK ([Status] IN ('A','B'))
)
