package io.github.brocadebyte.edunexus.learning.service;

import io.github.brocadebyte.edunexus.common.domain.dto.PageDTO;
import io.github.brocadebyte.edunexus.learning.domain.dto.NoteFormDTO;
import io.github.brocadebyte.edunexus.learning.domain.po.Note;
import com.baomidou.mybatisplus.extension.service.IService;
import io.github.brocadebyte.edunexus.learning.domain.query.NoteAdminPageQuery;
import io.github.brocadebyte.edunexus.learning.domain.query.NotePageQuery;
import io.github.brocadebyte.edunexus.learning.domain.vo.NoteAdminDetailVO;
import io.github.brocadebyte.edunexus.learning.domain.vo.NoteAdminVO;
import io.github.brocadebyte.edunexus.learning.domain.vo.NoteVO;

/**
 * <p>
 *  服务类
 * </p>
 *
 * @author 虎哥
 */
public interface INoteService extends IService<Note> {

    void saveNote(NoteFormDTO noteDTO);

    void gatherNote(Long id);

    void removeGatherNote(Long id);

    void updateNote(NoteFormDTO noteDTO);

    PageDTO<NoteVO> queryNotePage(NotePageQuery query);

    PageDTO<NoteAdminVO> queryNotePageForAdmin(NoteAdminPageQuery query);

    NoteAdminDetailVO queryNoteDetailForAdmin(Long id);

    void hiddenNote(Long id, boolean hidden);

    void removeMyNote(Long id);
}
