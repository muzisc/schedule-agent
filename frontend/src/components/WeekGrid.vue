<template>
  <div class="grid">
    <!-- 表头：左上角留空 + 7 天 -->
    <div class="corner"></div>
    <div
      v-for="(day, index) in days"
      :key="`head-${day.date}`"
      class="day-head"
      :class="{ today: day.isToday, weekend: index >= 5 }"
    >
      <div class="wd">{{ day.weekdayLabel }}</div>
      <div class="dd">{{ day.dayLabel }}</div>
    </div>

    <!-- 时间轴 -->
    <div class="time-col" :style="{ height: totalHeight + 'px' }">
      <div
        v-for="hour in hours"
        :key="`t-${hour}`"
        class="hour-label"
        :style="{ height: hourHeight + 'px' }"
      >
        {{ String(hour).padStart(2, '0') }}:00
      </div>
    </div>

    <!-- 每天的列 -->
    <div
      v-for="(day, index) in days"
      :key="`col-${day.date}`"
      class="day-col"
      :class="{ today: day.isToday, weekend: index >= 5 }"
      :style="{ height: totalHeight + 'px' }"
    >
      <div
        v-for="hour in hours"
        :key="`cell-${day.date}-${hour}`"
        class="hour-cell"
        :style="{ height: hourHeight + 'px' }"
        @click="$emit('select-slot', { date: day.date, hour })"
      ></div>

      <div
        v-for="(block, index) in layoutByDay[day.date] || []"
        :key="`b-${day.date}-${index}`"
        class="block"
        :style="blockStyle(block)"
        :title="`${block.title} ${block.timeText}${block.weeks ? ` · ${block.weeks}周` : ''}`"
        @click.stop="$emit('block-click', block)"
      >
        <div class="block-title">{{ block.title }}</div>
        <div class="block-time">{{ block.timeText }}</div>
        <div v-if="block.weeks && block.endMin - block.startMin >= 90" class="block-weeks">
          {{ block.weeks }}周
        </div>
      </div>

      <div v-if="day.isToday && nowTop !== null" class="now-line" :style="{ top: nowTop + 'px' }">
        <span class="now-dot"></span>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed } from 'vue'

const props = defineProps({
  days: { type: Array, required: true },
  blocksByDay: { type: Object, default: () => ({}) },
  hourStart: { type: Number, default: 6 },
  hourEnd: { type: Number, default: 24 },
  hourHeight: { type: Number, default: 52 },
})

defineEmits(['select-slot', 'block-click'])

const hours = computed(() => {
  const result = []
  for (let h = props.hourStart; h < props.hourEnd; h += 1) result.push(h)
  return result
})

const totalHeight = computed(() => hours.value.length * props.hourHeight)
const startMin = computed(() => props.hourStart * 60)
const endMin = computed(() => props.hourEnd * 60)

/**
 * 同一时段可能同时有多块内容（不同周次的课、课程与日程、计划与课）。
 * 直接叠在一起文字会糊，这里按"车道"并排：互相重叠的块分到不同列，
 * 不重叠的块仍占满整列。
 */
const layoutByDay = computed(() => {
  const result = {}
  for (const day of props.days) {
    result[day.date] = layoutBlocks(props.blocksByDay[day.date] || [])
  }
  return result
})

function layoutBlocks(blocks) {
  const sorted = blocks.slice().sort((a, b) => a.startMin - b.startMin || a.endMin - b.endMin)

  // 传递重叠的块归成一组，组内再分车道
  const groups = []
  let current = []
  let groupEnd = -1
  for (const block of sorted) {
    if (current.length && block.startMin >= groupEnd) {
      groups.push(current)
      current = []
      groupEnd = -1
    }
    current.push(block)
    groupEnd = Math.max(groupEnd, block.endMin)
  }
  if (current.length) groups.push(current)

  const laidOut = []
  for (const group of groups) {
    const laneEnds = []
    const placed = []
    for (const block of group) {
      let lane = laneEnds.findIndex((end) => end <= block.startMin)
      if (lane === -1) {
        lane = laneEnds.length
        laneEnds.push(block.endMin)
      } else {
        laneEnds[lane] = block.endMin
      }
      placed.push({ ...block, lane })
    }
    for (const block of placed) {
      laidOut.push({ ...block, laneCount: laneEnds.length })
    }
  }
  return laidOut
}

// 红线的位置：只在今天、且当前时间落在这个时间窗内才画
const nowTop = computed(() => {
  const now = new Date()
  const minutes = now.getHours() * 60 + now.getMinutes()
  if (minutes < startMin.value || minutes > endMin.value) return null
  return ((minutes - startMin.value) / 60) * props.hourHeight
})

function blockStyle(block) {
  const top = ((block.startMin - startMin.value) / 60) * props.hourHeight
  const height = Math.max(((block.endMin - block.startMin) / 60) * props.hourHeight, 18)
  const lanes = block.laneCount || 1
  const lane = block.lane || 0
  return {
    top: `${top}px`,
    height: `${height}px`,
    left: `calc(${(lane / lanes) * 100}% + 4px)`,
    width: `calc(${100 / lanes}% - 8px)`,
    right: 'auto',
    borderLeftColor: block.color || '#409eff',
    background: `${block.color || '#409eff'}1f`,
  }
}
</script>

<style scoped>
.grid {
  display: grid;
  grid-template-columns: 58px repeat(7, minmax(0, 1fr));
  background: var(--app-surface);
  border: 1px solid var(--app-border);
  border-radius: var(--app-radius-lg);
  overflow: hidden;
  box-shadow: var(--app-shadow-card);
}

.corner {
  height: 56px;
  border-right: 1px solid var(--app-border);
  border-bottom: 1px solid var(--app-border);
  background: var(--app-surface-soft);
}

.day-head {
  height: 56px;
  border-right: 1px solid var(--app-border);
  border-bottom: 1px solid var(--app-border);
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  line-height: 1.25;
  background: var(--app-surface-soft);
}

.day-head.today {
  background: var(--app-primary-soft);
}

.day-head.weekend:not(.today) {
  background: #fbfcfe;
}

.wd {
  font-size: 12px;
  color: var(--app-text-secondary);
}

.dd {
  font-size: 15px;
  font-weight: 600;
  color: var(--app-text);
  margin-top: 2px;
}

.day-head.today .wd {
  color: var(--app-primary);
  font-weight: 600;
}

.day-head.today .dd {
  color: #fff;
  background: var(--app-primary);
  padding: 1px 8px;
  border-radius: 999px;
  font-size: 12px;
}

.time-col {
  border-right: 1px solid var(--app-border);
}

.hour-label {
  font-size: 11px;
  color: var(--app-text-muted);
  text-align: right;
  padding-right: 8px;
  transform: translateY(-6px);
  font-variant-numeric: tabular-nums;
}

.day-col {
  position: relative;
  border-right: 1px solid var(--app-border-soft);
  background: var(--app-surface);
}

.day-col.today {
  background: #f8fbff;
}

.day-col.weekend {
  background: #fbfcfe;
}

.day-col.weekend.today {
  background: #f8fbff;
}

.hour-cell {
  border-bottom: 1px dashed #f2f4f8;
  cursor: pointer;
}

.hour-cell:hover {
  background: var(--app-primary-soft);
}

.block {
  position: absolute;
  left: 4px;
  right: 4px;
  border-left: 3px solid var(--app-primary);
  border-radius: 6px;
  padding: 4px 6px;
  overflow: hidden;
  font-size: 12px;
  color: var(--app-text);
  cursor: default;
  box-shadow: 0 1px 2px rgba(16, 24, 40, 0.06);
}

.block-title {
  font-weight: 600;
  white-space: nowrap;
  text-overflow: ellipsis;
  overflow: hidden;
}

.block-time {
  font-size: 10.5px;
  color: var(--app-text-secondary);
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.block-weeks {
  font-size: 10px;
  color: var(--app-text-muted);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.now-line {
  position: absolute;
  left: 0;
  right: 0;
  height: 0;
  border-top: 1.5px solid var(--app-danger);
  z-index: 3;
  pointer-events: none;
}

.now-dot {
  position: absolute;
  left: -4px;
  top: -4px;
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--app-danger);
}
</style>
