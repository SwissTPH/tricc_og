# Frontend Undo Manager Requirements

## Overview

This document defines the requirements for implementing undo/redo functionality across the TRICC frontend application. The system provides multi-level undo management for activities, segments, and projects with intuitive UI controls and keyboard shortcuts.

## Original Requirements

**User Request**: "in frontend, please add an undomanager per activity, segment and project"

This translates to implementing undo/redo functionality at three distinct levels within the TRICC application:

1. **Activity Level**: Undo/redo changes within individual activities (nodes, edges, properties)
2. **Segment Level**: Undo/redo changes to activity segments and their configurations
3. **Project Level**: Undo/redo project-wide changes (metadata, activity management)

## Detailed Requirements Extracted from Code Analysis

### 1. Core Undo Manager System

#### Generic UndoManager Class (`utils/undoManager.ts`)
- **Purpose**: Reusable undo/redo system with configurable history depth
- **Features**:
  - Deep cloning for state preservation
  - Configurable maximum history size (default: 50 operations)
  - State recording and restoration
  - Keyboard shortcut support (Ctrl+Z, Ctrl+Y)
- **API**:
  - `recordState(state)`: Record a new state
  - `undo()`: Undo last operation
  - `redo()`: Redo last undone operation
  - `canUndo()`: Check if undo is available
  - `canRedo()`: Check if redo is available

### 2. Activity-Level Undo Management

#### Requirements (`hooks/useActivityUndo.ts`)
- **Scope**: Changes within individual activities in the ActivityEditor
- **Tracked Operations**:
  - Node additions, deletions, and property changes
  - Edge creation, deletion, and logic updates
  - Concept assignments and option modifications
  - Position changes and layout updates
- **Integration Points**:
  - ReactFlow state management (nodes, edges)
  - Node properties panel updates
  - Edge logic editor changes
  - Concept selector assignments
- **UI Integration**: Undo/redo buttons in ActivityEditor toolbar

#### Connection Handling
- **Option Connections**: Special handling for connections from select node options
- **Auto Logic Generation**: CQL conditions automatically generated for option connections (e.g., `$this = 'yes'`)
- **Handle Management**: Option handles prefixed with `option_` for identification

### 3. Project-Level Undo Management

#### Requirements (`hooks/useProjectUndo.ts`)
- **Scope**: Project-wide changes in ProjectDashboard
- **Tracked Operations**:
  - Project metadata changes (title, description)
  - Activity creation, deletion, and renaming
  - Project import/export operations
  - Activity reordering and configuration
- **Integration Points**:
  - Project metadata updates
  - Activity list management
  - Import/export functionality
- **UI Integration**: Undo/redo buttons in ProjectDashboard header

### 4. Segment-Level Undo Management

#### Requirements (`hooks/useSegmentUndo.ts`)
- **Scope**: Activity segment operations and configurations
- **Tracked Operations** (Future Implementation):
  - Segment creation, deletion, and renaming
  - Trigger configuration changes
  - Activity-to-segment assignments
  - Segment logic and conditions
- **Current Status**: Hook structure prepared for future UI integration

### 5. User Interface Requirements

#### Toolbar Integration
- **ActivityEditor**: Undo/redo buttons in left toolbar
- **ProjectDashboard**: Undo/redo buttons in header action area
- **Button States**: Enabled/disabled based on available operations
- **Tooltips**: Descriptive text showing keyboard shortcuts

#### Keyboard Shortcuts
- **Undo**: `Ctrl+Z` (Windows/Linux) or `Cmd+Z` (Mac)
- **Redo**: `Ctrl+Y` (Windows/Linux) or `Cmd+Y` (Mac)
- **Global Support**: Shortcuts work across all editors
- **Conflict Prevention**: Proper event handling to prevent browser conflicts

#### Visual Feedback
- **Button States**: Clear indication of available operations
- **Status Indicators**: Tooltips and visual cues
- **Error Prevention**: Disabled states when operations unavailable

### 6. Technical Requirements

#### State Management
- **Deep Cloning**: Ensure state immutability and proper restoration
- **Debounced Recording**: Prevent excessive history entries during rapid changes
- **Memory Management**: Configurable history limits to prevent memory leaks
- **Error Handling**: Graceful fallbacks for complex object serialization

#### Performance Considerations
- **Debouncing**: 300ms delay for state recording during rapid operations
- **History Limits**: Maximum 50 operations per manager instance
- **Efficient Updates**: String-based comparison for deep object changes
- **Cleanup**: Proper cleanup of timers and event listeners

#### Data Integrity
- **State Validation**: Ensure restored states are valid
- **Consistency Checks**: Verify relationships between restored objects
- **Fallback Handling**: Safe fallbacks when state restoration fails

### 7. Integration Requirements

#### ReactFlow Integration
- **Node State**: Seamless integration with ReactFlow's node management
- **Edge State**: Proper handling of edge connections and properties
- **Event Handling**: Integration with ReactFlow's connection events
- **Visual Updates**: Immediate UI updates after undo/redo operations

#### Auto-Save Compatibility
- **Non-Interference**: Undo operations don't conflict with auto-save
- **State Sync**: Proper synchronization between undo history and saved state
- **Recovery**: Ability to undo operations after auto-save

#### Multi-Level Coordination
- **Independent Histories**: Each level maintains separate undo history
- **Context Preservation**: Operations remain valid within their context
- **Cross-Level Updates**: Proper handling when operations affect multiple levels

### 8. Testing Requirements

#### Functional Testing
- **Basic Operations**: Undo/redo single operations
- **Complex Sequences**: Multiple operations with proper state restoration
- **Edge Cases**: Empty history, maximum history limits, rapid operations
- **Cross-Level**: Operations that span multiple management levels

#### UI Testing
- **Button States**: Proper enable/disable behavior
- **Keyboard Shortcuts**: Global shortcut functionality
- **Visual Feedback**: Correct tooltip and status displays
- **Accessibility**: Keyboard navigation and screen reader support

#### Integration Testing
- **ReactFlow**: Proper integration with graph operations
- **Auto-Save**: Compatibility with background saving
- **State Persistence**: Behavior across page refreshes
- **Memory Usage**: Performance under extended usage

### 9. Future Enhancement Requirements

#### Advanced Features (Phase 2)
- **Selective Undo**: Ability to undo specific operations out of sequence
- **Operation Groups**: Grouping related operations for batch undo
- **Visual History**: Timeline view of operations with previews
- **Collaboration**: Multi-user undo/redo coordination

#### Performance Optimizations (Phase 2)
- **Lazy Loading**: On-demand loading of historical states
- **Compression**: Storage-efficient state representations
- **Background Processing**: Non-blocking undo/redo operations

## Implementation Status

### ✅ Completed
- Generic UndoManager class with full functionality
- Activity-level undo with ReactFlow integration
- Project-level undo with dashboard integration
- Segment-level undo hook (prepared for future use)
- UI integration with buttons and tooltips
- Keyboard shortcuts (Ctrl+Z, Ctrl+Y)
- Option connection handling and auto-logic generation
- Debounced recording and memory management
- Error handling and state validation

### 🔄 Ready for Testing
- End-to-end undo/redo functionality across all levels
- UI responsiveness and user experience
- Performance under normal usage patterns
- Integration with existing workflows

### 📋 Future Work
- Segment-level UI integration
- Advanced features (selective undo, visual history)
- Performance optimizations for large projects
- Collaboration features

## Conclusion

The undo manager implementation provides comprehensive undo/redo functionality across all levels of the TRICC application. The system is designed for reliability, performance, and user experience, with room for future enhancements as the application grows.