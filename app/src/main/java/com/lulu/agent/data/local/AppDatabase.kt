package com.lulu.agent.data.local

import android.content.Context
import androidx.room.Database
import androidx.room.Room
import androidx.room.RoomDatabase
import androidx.room.migration.Migration
import androidx.sqlite.db.SupportSQLiteDatabase
import com.lulu.agent.data.local.dao.ChatMessageDao
import com.lulu.agent.data.local.dao.CompanyDao
import com.lulu.agent.data.local.dao.JobDao
import com.lulu.agent.data.local.dao.KnowledgeDao
import com.lulu.agent.data.local.dao.LLMAuditDao
import com.lulu.agent.data.local.entity.ChatMessageEntity
import com.lulu.agent.data.local.entity.CompanyEntity
import com.lulu.agent.data.local.entity.JobEntity
import com.lulu.agent.data.local.entity.KnowledgeEntity
import com.lulu.agent.data.local.entity.LLMAuditLogEntity

@Database(
    entities = [
        JobEntity::class,
        CompanyEntity::class,
        LLMAuditLogEntity::class,
        ChatMessageEntity::class, // 聊天记忆
        KnowledgeEntity::class // 知识库
    ],
    version = 4,
    exportSchema = false
)
abstract class AppDatabase : RoomDatabase() {

    abstract fun jobDao(): JobDao
    abstract fun companyDao(): CompanyDao
    abstract fun llmAuditDao(): LLMAuditDao
    abstract fun chatMessageDao(): ChatMessageDao
    abstract fun knowledgeDao(): KnowledgeDao

    companion object {
        private const val DB_NAME = "boss_agent.db"

        private val MIGRATION_2_3 = object : Migration(2, 3) {
            override fun migrate(db: SupportSQLiteDatabase) {
                db.execSQL("ALTER TABLE jobs ADD COLUMN deep_analysis TEXT NOT NULL DEFAULT ''")
            }
        }

        private val MIGRATION_3_4 = object : Migration(3, 4) {
            override fun migrate(db: SupportSQLiteDatabase) {
                db.execSQL(
                    "CREATE TABLE IF NOT EXISTS `knowledge` (" +
                        "`id` INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT, " +
                        "`category` TEXT NOT NULL, " +
                        "`title` TEXT NOT NULL, " +
                        "`content` TEXT NOT NULL, " +
                        "`tags` TEXT NOT NULL, " +
                        "`weight` INTEGER NOT NULL, " +
                        "`enabled` INTEGER NOT NULL, " +
                        "`created_at` INTEGER NOT NULL, " +
                        "`updated_at` INTEGER NOT NULL)"
                )
                db.execSQL("CREATE INDEX IF NOT EXISTS `index_knowledge_category` ON `knowledge` (`category`)")
                db.execSQL("CREATE INDEX IF NOT EXISTS `index_knowledge_enabled` ON `knowledge` (`enabled`)")
                db.execSQL("CREATE INDEX IF NOT EXISTS `index_knowledge_updated_at` ON `knowledge` (`updated_at`)")
            }
        }

        @Volatile
        private var INSTANCE: AppDatabase? = null

        fun getInstance(context: Context): AppDatabase {
            return INSTANCE ?: synchronized(this) {
                INSTANCE ?: Room.databaseBuilder(
                    context.applicationContext,
                    AppDatabase::class.java,
                    DB_NAME
                )
                    .addMigrations(MIGRATION_2_3, MIGRATION_3_4)
                    .fallbackToDestructiveMigration()
                    .build()
                    .also { INSTANCE = it }
            }
        }
    }
}