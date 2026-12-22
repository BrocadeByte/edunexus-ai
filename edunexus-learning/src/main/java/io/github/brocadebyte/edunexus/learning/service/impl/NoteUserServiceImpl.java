package io.github.brocadebyte.edunexus.learning.service.impl;

import io.github.brocadebyte.edunexus.learning.domain.po.NoteUser;
import io.github.brocadebyte.edunexus.learning.mapper.NoteUserMapper;
import io.github.brocadebyte.edunexus.learning.service.INoteUserService;
import com.baomidou.mybatisplus.extension.service.impl.ServiceImpl;
import org.springframework.stereotype.Service;

/**
 * <p>
 *  服务实现类
 * </p>
 *
 * @author 虎哥
 */
@Service
public class NoteUserServiceImpl extends ServiceImpl<NoteUserMapper, NoteUser> implements INoteUserService {

}
